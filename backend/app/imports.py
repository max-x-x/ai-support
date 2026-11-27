"""PostgreSQL import jobs; immutable staged inputs, bounded parsing, atomic heads."""

import hashlib
import json
import os
import time
from collections import Counter
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .catalog_parser import MAX_BYTES, CatalogError, read_catalog
from .config import settings
from .content import safe_url, sha

PARSER_VERSION = 1
KINDS = ("catalog", "knowledge")
OFFER_FIELDS = (
    "offer_id",
    "product_key",
    "group_id",
    "category_id",
    "name",
    "name_normalized",
    "name_hash",
    "vendor",
    "vendor_code",
    "vendor_code_normalized",
    "product_type",
    "url",
    "price",
    "price_raw",
    "price_state",
    "currency",
    "currency_raw",
    "available",
    "needs_confirmation",
    "license_kind",
    "license",
    "params",
    "attributes",
    "description",
    "source_data",
    "flags",
    "content_hash",
    "search_text",
)
JSON_FIELDS = {"license", "params", "attributes", "source_data", "flags"}


def sources():
    path = Path(os.environ.get("IMPORT_ROOT", "/imports")) / "sources.json"
    return json.loads(path.read_text()) if path.exists() else {}


def source_path(metadata):
    root = Path(
        os.environ.get("UPDATE_ROOT", "/updates")
        if metadata.get("storage") == "updates"
        else os.environ.get("IMPORT_ROOT", "/imports")
    ).resolve()
    path = root / metadata["filename"]
    if path.is_symlink() or path.resolve().parent != root or not path.is_file():
        raise CatalogError("source_unavailable")
    if path.stat().st_size > MAX_BYTES:
        raise CatalogError("source_size_limit")
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    if checksum != metadata["sha256"]:
        raise CatalogError("source_checksum_mismatch")
    return path


def progress(conn, run_id, count):
    conn.execute("UPDATE import_runs SET progress=%s WHERE id=%s", (count, run_id))


def load_catalog(conn, monitor, run, path):
    stats = Counter()
    metadata = {}
    categories = []
    known_categories = set()
    batch = []

    def flush():
        if not batch:
            return
        columns = ",".join(("import_id", *OFFER_FIELDS))
        with conn.cursor().copy("COPY catalog_offers (" + columns + ") FROM STDIN") as copy:
            for offer in batch:
                copy.write_row(
                    [run["id"]]
                    + [Jsonb(offer[k]) if k in JSON_FIELDS else offer[k] for k in OFFER_FIELDS]
                )
        batch.clear()
        progress(monitor, run["id"], stats["offers"])

    def flush_categories():
        if not categories:
            return
        with conn.cursor().copy(
            "COPY catalog_categories(import_id,category_id,parent_id,name) FROM STDIN"
        ) as copy:
            for category in categories:
                copy.write_row(
                    (run["id"], category["category_id"], category["parent_id"], category["name"])
                )
        categories.clear()

    for kind, value in read_catalog(path):
        if kind == "metadata":
            metadata = value
        elif kind == "category":
            if (
                not value["category_id"]
                or not value["name"]
                or value["category_id"] in known_categories
            ):
                raise CatalogError("invalid_category")
            known_categories.add(value["category_id"])
            categories.append(value)
            stats["categories"] += 1
        else:
            flush_categories()
            if value["category_id"] and value["category_id"] not in known_categories:
                raise CatalogError("unknown_category")
            stats["offers"] += 1
            stats["price_" + value["price_state"]] += 1
            stats["product_" + value["product_type"]] += 1
            stats["license_" + value["license_kind"]] += 1
            stats["empty_vendor_code"] += not bool(value["vendor_code"])
            stats["needs_confirmation"] += value["needs_confirmation"]
            stats["repeated_param_names"] += len({p["name"] for p in value["params"]}) < len(
                value["params"]
            )
            stats["placeholder_values"] += sum(
                v is None for values in value["attributes"].values() for v in values
            )
            for flag in value["flags"]:
                stats[flag] += 1
            batch.append(value)
            if len(batch) >= 300:
                flush()
    flush_categories()
    flush()
    if not stats["offers"] or not stats["categories"]:
        raise CatalogError("empty_catalog")
    return {**stats, **metadata}


def load_knowledge(conn, monitor, run, path):
    if path.stat().st_size > 20 * 1024 * 1024:
        raise CatalogError("knowledge_size_limit")
    payload = json.loads(path.read_text())
    articles = payload.get("articles", [])
    if payload.get("schema_version") != 1 or not 1 <= len(articles) <= 200:
        raise CatalogError("invalid_knowledge_schema")
    stats = Counter()
    for article in articles:
        url = article["url"]
        if not safe_url(url) or article["source_id"] != sha(url):
            raise CatalogError("invalid_knowledge_source")
        product = article["product"]
        prefix = {
            "store": "https://store.softline.ru/delivery_info/",
            "lk": "https://docs.softline.com/ru-ru/lk/",
            "id": "https://docs.softline.com/ru-ru/id/",
        }.get(product)
        if not prefix or not url.startswith(prefix):
            raise CatalogError("knowledge_scope_mismatch")
        records = article["chunks"]
        if (
            not 1 <= len(records) <= 500
            or sha("\n".join(c["text"] for c in records)) != article["content_hash"]
        ):
            raise CatalogError("knowledge_content_mismatch")
        conn.execute(
            "INSERT INTO knowledge_sources(source_id,url) VALUES(%s,%s) ON CONFLICT(source_id) DO NOTHING",
            (article["source_id"], url),
        )
        conn.execute(
            """INSERT INTO knowledge_documents(import_id,source_id,title,url,product,audience,fetched_at,content_hash,html_sha256,links)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                run["id"],
                article["source_id"],
                article["title"],
                url,
                product,
                article["audience"],
                article["fetched_at"],
                article["content_hash"],
                article["html_sha256"],
                Jsonb(article["links"]),
            ),
        )
        for index, chunk in enumerate(records):
            if (
                not 1 <= len(chunk["text"]) <= 1800
                or sha(chunk["text"]) != chunk["content_hash"]
                or chunk["url"].split("#")[0] != url
            ):
                raise CatalogError("invalid_knowledge_chunk")
            chunk_id = sha(article["source_id"] + ":" + str(index) + ":" + chunk["content_hash"])
            conn.execute(
                """INSERT INTO knowledge_chunks(import_id,chunk_id,source_id,position,heading,body,url,content_hash,title)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    run["id"],
                    chunk_id,
                    article["source_id"],
                    index,
                    chunk["heading"],
                    chunk["text"],
                    chunk["url"],
                    chunk["content_hash"],
                    article["title"],
                ),
            )
            stats["chunks"] += 1
        stats["documents"] += 1
        stats["product_" + product] += 1
        for link in article["links"]:
            stats["links_" + link["status"]] += 1
        progress(monitor, run["id"], stats["documents"])
    return {**stats, "collected_at": payload["collected_at"], "scope": payload.get("scope", "")}


def process_import():
    """One serialized import, independent of the chat outbox loop.

    Session lock is released automatically on a crash. All staged rows roll back;
    another worker can reclaim the running job without losing the current head.
    """
    with psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row) as monitor:
        if not monitor.execute("SELECT pg_try_advisory_lock(719100) AS acquired").fetchone()[
            "acquired"
        ]:
            return False
        run = monitor.execute(
            "SELECT * FROM import_runs WHERE status IN ('queued','running') ORDER BY requested_at LIMIT 1"
        ).fetchone()
        if not run:
            return False
        started = time.monotonic()
        try:
            if run["attempts"] >= 3:
                raise CatalogError("interrupted_too_often")
            monitor.execute(
                "UPDATE import_runs SET status='running',attempts=attempts+1,started_at=now(),error_code=NULL,error_message=NULL WHERE id=%s",
                (run["id"],),
            )
            path = source_path(run["source_metadata"])
            old_head = monitor.execute(
                "SELECT import_id,activated_at FROM data_heads WHERE kind=%s", (run["kind"],)
            ).fetchone()
            update = monitor.execute(
                "SELECT expected_import_id,expected_activated_at,head_captured FROM update_jobs WHERE import_id=%s AND status='importing'",
                (run["id"],),
            ).fetchone()
            if update:
                old_head = (
                    {
                        "import_id": update["expected_import_id"],
                        "activated_at": update["expected_activated_at"],
                    }
                    if update["expected_import_id"]
                    else None
                )
            with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
                conn.execute("SET LOCAL statement_timeout='90s'")
                # No partial rows of interrupted transactions survive; retries use the same run ID.
                stats = (load_catalog if run["kind"] == "catalog" else load_knowledge)(
                    conn, monitor, run, path
                )
                old_id = old_head["import_id"] if old_head else None
                table, key = (
                    ("catalog_offers", "offer_id")
                    if run["kind"] == "catalog"
                    else ("knowledge_documents", "source_id")
                )
                changes = conn.execute(
                    f"""SELECT count(*) FILTER(WHERE a.{key} IS NULL) AS added,
                    count(*) FILTER(WHERE b.{key} IS NULL) AS removed,
                    count(*) FILTER(WHERE a.{key} IS NOT NULL AND b.{key} IS NOT NULL AND a.content_hash<>b.content_hash) AS changed,
                    count(*) FILTER(WHERE a.content_hash=b.content_hash) AS unchanged
                    FROM (SELECT {key},content_hash FROM {table} WHERE import_id=%s) a
                    FULL JOIN (SELECT {key},content_hash FROM {table} WHERE import_id=%s) b USING({key})""",
                    (old_id, run["id"]),
                ).fetchone()
                stats.update(changes=changes, compared_to=str(old_id) if old_id else None)
                conn.execute("SELECT pg_advisory_xact_lock(719101)")
                current = conn.execute(
                    "SELECT import_id,activated_at FROM data_heads WHERE kind=%s", (run["kind"],)
                ).fetchone()
                activate = current == old_head and (not update or update["head_captured"])
                stats.update(
                    {
                        "elapsed_seconds": round(time.monotonic() - started, 2),
                        "auto_activated": activate,
                    }
                )
                conn.execute(
                    "UPDATE import_runs SET status='succeeded',stats=%s,finished_at=now() WHERE id=%s",
                    (Jsonb(stats), run["id"]),
                )
                if activate:
                    conn.execute(
                        """INSERT INTO data_heads(kind,import_id) VALUES(%s,%s) ON CONFLICT(kind)
                        DO UPDATE SET import_id=excluded.import_id,activated_at=now()""",
                        (run["kind"], run["id"]),
                    )
                conn.execute(
                    "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,'import.succeeded',%s)",
                    (
                        run["requested_by"],
                        Jsonb(
                            {
                                "import_id": str(run["id"]),
                                "kind": run["kind"],
                                "activated": activate,
                            }
                        ),
                    ),
                )
            print(
                json.dumps(
                    {
                        "event": "import.succeeded",
                        "kind": run["kind"],
                        "id": str(run["id"]),
                        "elapsed_seconds": stats["elapsed_seconds"],
                    }
                ),
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001 — job boundary; no source text or credentials in diagnostics
            code = str(exc) if isinstance(exc, CatalogError) else type(exc).__name__
            monitor.execute(
                """UPDATE import_runs SET status='failed',finished_at=now(),error_code=%s,
                error_message='Импорт отклонён. Рабочая версия сохранена.' WHERE id=%s""",
                (code[:120], run["id"]),
            )
            print(
                json.dumps({"event": "import.failed", "id": str(run["id"]), "code": code[:120]}),
                flush=True,
            )
        return True
