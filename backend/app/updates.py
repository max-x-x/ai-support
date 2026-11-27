"""Daily/manual fetch of a fixed public allowlist; PG jobs and one local worker."""

import hashlib
import ipaddress
import json
import os
import socket
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
from fastapi import APIRouter, Request
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .catalog_parser import CatalogError
from .config import settings
from .data_api import Kind, admin
from .db import many, one, pool
from .imports import PARSER_VERSION
from .knowledge_parser import extract_article
from .security import error, staff

router = APIRouter(prefix="/api/staff/updates")
FEED = "https://store.softline.ru/feeds/Mindbox.yml.gz"
KB = [("https://store.softline.ru/delivery_info/", "store", "buyer")]
for product, names in (
    (
        "lk",
        "create-order invoices unpaid-invoices change-order closing-documents invoice-statuses view-statuses edo cancel-order order-contact fulfillment products-overview renewal trial-license create-lk login lk-password lk-email mailings-management",
    ),
    (
        "id",
        "about login password logout registration profile delete-user authorization-data change-password change-name change-user",
    ),
):
    KB.extend(
        (f"https://docs.softline.com/ru-ru/{product}/{name}", product, "customer")
        for name in names.split()
    )
ALLOWED = {FEED, *(url for url, _, _ in KB)}


def validate_target(url):
    if url not in ALLOWED:
        raise CatalogError("update_source_not_allowed")
    host = urlsplit(url).hostname
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise CatalogError("update_source_address_rejected")


def download(url, destination, maximum, deadline, *, raw=False):
    validate_target(url)
    count = 0
    with (
        httpx.Client(
            timeout=httpx.Timeout(30, connect=10), follow_redirects=False, trust_env=False
        ) as client,
        client.stream(
            "GET",
            url,
            headers={"User-Agent": "SoftlineSupportLocalImport/0.6", "Accept-Encoding": "identity"},
        ) as response,
    ):
        if response.status_code != 200:
            raise CatalogError(f"source_http_{response.status_code}")
        with destination.open("wb") as stream:
            chunks = response.iter_raw(65536) if raw else response.iter_bytes(65536)
            for chunk in chunks:
                count += len(chunk)
                if count > maximum or time.monotonic() > deadline:
                    raise CatalogError("source_download_limit")
                stream.write(chunk)
    if not count:
        raise CatalogError("source_empty")
    return count


def fetch_snapshot(kind):
    root = Path(os.environ.get("UPDATE_ROOT", "/updates"))
    root.mkdir(exist_ok=True)
    deadline = time.monotonic() + 180
    with tempfile.TemporaryDirectory(prefix="fetch-", dir=root) as tmp:
        temp = Path(tmp)
        if kind == "catalog":
            path, suffix = temp / "catalog.gz", ".xml.gz"
            # Store returns Content-Encoding:gzip even for Accept-Encoding:identity.
            # Preserve the compressed wire body; the bounded importer decompresses it.
            download(FEED, path, 100 * 1024 * 1024, deadline, raw=True)
            metadata = {
                "source_url": FEED,
                "source_key": "softline-live-catalog",
                "label": "Официальный каталог Store",
            }
        else:

            def article(source):
                url, product, audience = source
                path = temp / (hashlib.sha256(url.encode()).hexdigest() + ".html")
                download(url, path, 4 * 1024 * 1024, deadline)
                return extract_article(
                    path.read_bytes(), url, product, audience, datetime.now(UTC).isoformat()
                )

            with ThreadPoolExecutor(max_workers=3) as executor:
                articles = list(executor.map(article, KB))
            for a in articles:
                a.pop("anchors", None)
            path, suffix = temp / "knowledge.json", ".json"
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "articles": articles,
                        "collected_at": datetime.now(UTC).isoformat(),
                        "scope": "Store FAQ + customer LK and Softline ID; fixed 31 public pages",
                    },
                    ensure_ascii=False,
                )
            )
            metadata = {
                "source_key": "softline-live-kb",
                "label": "Публичная база знаний Softline",
                "articles": len(articles),
            }
        with path.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        target = root / (checksum + suffix)
        if not target.exists():
            path.chmod(0o444)
            path.replace(target)
        return {
            **metadata,
            "storage": "updates",
            "filename": target.name,
            "sha256": checksum,
            "bytes": target.stat().st_size,
            "checked_at": datetime.now(UTC).isoformat(),
        }


def schedule_due(conn):
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(719111)")
        rows = conn.execute(
            "SELECT * FROM update_schedules WHERE enabled AND next_run_at<=now() FOR UPDATE"
        ).fetchall()
        for row in rows:
            conn.execute(
                """INSERT INTO update_jobs(id,kind,trigger,scheduled_day)
                VALUES(%s,%s,'scheduled',(now() AT TIME ZONE 'UTC')::date) ON CONFLICT DO NOTHING""",
                (uuid4(), row["kind"]),
            )
            # Coalesce missed days: never create a catch-up storm after a laptop sleeps.
            conn.execute(
                "UPDATE update_schedules SET next_run_at=now()+interval '24 hours' WHERE kind=%s",
                (row["kind"],),
            )


def finish_update(conn, job, run, *, reused=False):
    """Publish under the same lock as imports/manual activation; preserve intervening choices."""
    conn.execute("SELECT pg_advisory_xact_lock(719101)")
    current = conn.execute(
        "SELECT import_id,activated_at FROM data_heads WHERE kind=%s", (job["kind"],)
    ).fetchone()
    expected = (
        {"import_id": job["expected_import_id"], "activated_at": job["expected_activated_at"]}
        if job["expected_import_id"]
        else None
    )
    code = run["error_code"]
    if run["status"] == "failed":
        state = "failed"
    elif current and current["import_id"] == run["id"]:
        state = "unchanged" if reused else "succeeded"
    elif job["head_captured"] and current == expected:
        conn.execute(
            """INSERT INTO data_heads(kind,import_id) VALUES(%s,%s) ON CONFLICT(kind)
            DO UPDATE SET import_id=excluded.import_id,activated_at=now()""",
            (job["kind"], run["id"]),
        )
        conn.execute(
            "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,'update.activated',%s)",
            (
                job["requested_by"],
                Jsonb(
                    {
                        "job_id": str(job["id"]),
                        "import_id": str(run["id"]),
                        "kind": job["kind"],
                        "reused": reused,
                    }
                ),
            ),
        )
        state = "succeeded"
    else:
        state, code = "superseded", "active_version_changed"
    conn.execute(
        "UPDATE update_jobs SET status=%s,error_code=%s,finished_at=now() WHERE id=%s",
        (state, code, job["id"]),
    )


def process_update():
    with psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row) as conn:
        if not conn.execute("SELECT pg_try_advisory_lock(719110) AS ok").fetchone()["ok"]:
            return False
        schedule_due(conn)
        for pending in conn.execute(
            """SELECT j.* FROM update_jobs j JOIN import_runs r ON r.id=j.import_id
            WHERE j.status='importing' AND r.status IN ('succeeded','failed')"""
        ).fetchall():
            with conn.transaction():
                run = conn.execute(
                    "SELECT * FROM import_runs WHERE id=%s", (pending["import_id"],)
                ).fetchone()
                finish_update(conn, pending, run)
        job = conn.execute(
            "SELECT * FROM update_jobs WHERE status IN ('queued','fetching') ORDER BY created_at LIMIT 1"
        ).fetchone()
        if not job:
            return False
        try:
            if job["attempts"] >= 3:
                raise CatalogError("update_interrupted_too_often")
            with conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(719101)")
                if not job["head_captured"]:
                    before = conn.execute(
                        "SELECT import_id,activated_at FROM data_heads WHERE kind=%s",
                        (job["kind"],),
                    ).fetchone()
                    conn.execute(
                        "UPDATE update_jobs SET expected_import_id=%s,expected_activated_at=%s,head_captured=true WHERE id=%s",
                        (
                            before["import_id"] if before else None,
                            before["activated_at"] if before else None,
                            job["id"],
                        ),
                    )
                job = conn.execute(
                    "UPDATE update_jobs SET status='fetching',attempts=attempts+1,started_at=now() WHERE id=%s RETURNING *",
                    (job["id"],),
                ).fetchone()
            source = fetch_snapshot(job["kind"])
            with conn.transaction():
                run = conn.execute(
                    """INSERT INTO import_runs(id,kind,source_key,source_sha256,parser_version,source_metadata,requested_by)
                    VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(kind,source_sha256,parser_version) DO NOTHING RETURNING *""",
                    (
                        uuid4(),
                        job["kind"],
                        source["source_key"],
                        source["sha256"],
                        PARSER_VERSION,
                        Jsonb(source),
                        job["requested_by"],
                    ),
                ).fetchone()
                if not run:
                    run = conn.execute(
                        "SELECT * FROM import_runs WHERE kind=%s AND source_sha256=%s AND parser_version=%s",
                        (job["kind"], source["sha256"], PARSER_VERSION),
                    ).fetchone()
                conn.execute(
                    """UPDATE update_jobs SET status='importing',import_id=%s,checked_at=now(),bytes=%s,checksum=%s,error_code=NULL
                    WHERE id=%s""",
                    (
                        run["id"],
                        source["bytes"],
                        source["sha256"],
                        job["id"],
                    ),
                )
                if run["status"] in ("succeeded", "failed"):
                    finish_update(conn, job, run, reused=True)
        except Exception as exc:  # noqa: BLE001 — job boundary, persist only a safe error code
            # Never expose server responses, URLs from errors, HTML or request credentials.
            code = str(exc) if isinstance(exc, CatalogError) else type(exc).__name__
            conn.execute(
                "UPDATE update_jobs SET status='failed',error_code=%s,finished_at=now() WHERE id=%s",
                (code[:100], job["id"]),
            )
        return True


@router.get("")
async def status(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        schedules = await many(conn, "SELECT * FROM update_schedules ORDER BY kind")
        jobs = await many(
            conn,
            "SELECT j.*,r.stats FROM update_jobs j LEFT JOIN import_runs r ON r.id=j.import_id ORDER BY j.created_at DESC LIMIT 40",
        )
        active = await many(
            conn,
            """SELECT h.kind,h.import_id,h.activated_at,r.source_metadata,r.stats,r.finished_at
            FROM data_heads h JOIN import_runs r ON r.id=h.import_id""",
        )
        return {
            "schedules": schedules,
            "jobs": jobs,
            "active": active,
            "interval_hours": 24,
            "sources": {"catalog": FEED, "knowledge": [x[0] for x in KB]},
        }


@router.post("/{kind}/run")
async def manual(kind: Kind, request: Request):
    actor = await admin(request)
    async with pool.connection() as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(719111)")
        existing = await one(
            conn,
            "SELECT id FROM update_jobs WHERE kind=%s AND status IN ('queued','fetching','importing')",
            (kind,),
        )
        if existing:
            return {"id": existing["id"], "duplicate": True}
        row = await one(
            conn,
            "INSERT INTO update_jobs(id,kind,trigger,requested_by) VALUES(%s,%s,'manual',%s) RETURNING id",
            (uuid4(), kind, actor["id"]),
        )
        return {**row, "duplicate": False}


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    expected_revision: int = Field(ge=1)


@router.post("/{kind}/schedule")
async def change_schedule(kind: Kind, data: Schedule, request: Request):
    actor = await admin(request)
    async with pool.connection() as conn:
        row = await one(
            conn,
            """UPDATE update_schedules SET enabled=%s,revision=revision+1,changed_at=now(),changed_by=%s,
            next_run_at=CASE WHEN %s AND NOT enabled THEN now()+interval '24 hours' ELSE next_run_at END
            WHERE kind=%s AND revision=%s RETURNING *""",
            (data.enabled, actor["id"], data.enabled, kind, data.expected_revision),
        )
        if not row:
            error(409, "revision", "Расписание изменилось. Обновите страницу.")
        await conn.execute(
            "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,'updates.schedule',%s)",
            (
                actor["id"],
                Jsonb({"kind": kind, "enabled": data.enabled, "revision": row["revision"]}),
            ),
        )
        return row
