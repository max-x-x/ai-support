from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .db import many, one, pool
from .imports import PARSER_VERSION, sources
from .search import CATALOG_SUMMARY, head, search_catalog, search_knowledge
from .security import error, staff

router = APIRouter(prefix="/api/staff")
Kind = Literal["catalog", "knowledge"]


async def admin(request):
    actor = await staff(request, True)
    if actor["role"] != "admin":
        error(403, "role", "Импорт и публикация доступны администратору.")
    return actor


@router.get("/imports")
async def import_list(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        rows = await many(
            conn,
            """SELECT r.*,h.import_id IS NOT NULL AS active FROM import_runs r
            LEFT JOIN data_heads h ON h.import_id=r.id
            WHERE r.source_key NOT LIKE 'curated:%%'
            ORDER BY r.requested_at DESC LIMIT 50""",
        )
    registered = {
        kind: {k: v for k, v in data.items() if k != "filename"} for kind, data in sources().items()
    }
    return {"sources": registered, "runs": rows}


@router.post("/imports/{kind}")
async def enqueue(kind: Kind, request: Request):
    actor = await admin(request)
    source = sources().get(kind)
    if not source:
        error(409, "source_missing", "Локальный снимок ещё не подготовлен.")
    async with pool.connection() as conn:
        row = await one(
            conn,
            """INSERT INTO import_runs(id,kind,source_key,source_sha256,parser_version,source_metadata,requested_by)
            VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(kind,source_sha256,parser_version) DO NOTHING RETURNING *""",
            (
                uuid4(),
                kind,
                source["source_key"],
                source["sha256"],
                PARSER_VERSION,
                Jsonb(source),
                actor["id"],
            ),
        )
        duplicate = not bool(row)
        if not row:
            row = await one(
                conn,
                "SELECT * FROM import_runs WHERE kind=%s AND source_sha256=%s AND parser_version=%s",
                (kind, source["sha256"], PARSER_VERSION),
            )
        return {"run": row, "duplicate": duplicate}


@router.post("/imports/runs/{run_id}/retry")
async def retry(run_id: UUID, request: Request):
    await admin(request)
    async with pool.connection() as conn:
        row = await one(
            conn,
            "UPDATE import_runs SET status='queued',attempts=0,error_code=NULL,error_message=NULL WHERE id=%s AND status='failed' RETURNING id",
            (run_id,),
        )
        if not row:
            error(409, "not_failed", "Повтор доступен только для завершившегося ошибкой импорта.")
    return {"ok": True}


class Activate(BaseModel):
    expected_active: UUID | None = None


@router.post("/imports/runs/{run_id}/activate")
async def activate(run_id: UUID, data: Activate, request: Request):
    actor = await admin(request)
    async with pool.connection() as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(719101)")
        run = await one(
            conn, "SELECT * FROM import_runs WHERE id=%s AND status='succeeded'", (run_id,)
        )
        if not run:
            error(409, "not_ready", "Версия ещё не прошла импорт.")
        if run["source_key"].startswith("curated:"):
            error(409, "curated", "Версии Q&A управляются в разделе одобрения знаний.")
        current = await head(conn, run["kind"])
        if (current["id"] if current else None) != data.expected_active:
            error(409, "head_changed", "Рабочая версия изменилась. Обновите список.")
        await conn.execute(
            """INSERT INTO data_heads(kind,import_id) VALUES(%s,%s) ON CONFLICT(kind)
            DO UPDATE SET import_id=excluded.import_id,activated_at=now()""",
            (run["kind"], run_id),
        )
        await conn.execute(
            "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,'import.activated',%s)",
            (actor["id"], Jsonb({"import_id": str(run_id), "kind": run["kind"]})),
        )
    return {"ok": True}


@router.get("/catalog/search")
async def catalog_search(
    request: Request,
    q: str = Query("", max_length=200),
    vendor: str | None = Query(None, max_length=300),
    category: str | None = Query(None, max_length=100),
    product_type: Literal["software", "hardware", "unknown"] | None = None,
    license_kind: Literal["new", "renewal", "upgrade", "unknown"] | None = None,
    price_state: Literal["positive", "zero", "missing", "invalid"] | None = None,
    available: bool | None = None,
    limit: int = Query(24, ge=1, le=100),
    offset: int = Query(0, ge=0, le=200000),
):
    await staff(request)
    async with pool.connection() as conn:
        return await search_catalog(
            conn,
            q,
            vendor=vendor,
            category=category,
            product_type=product_type,
            license_kind=license_kind,
            price_state=price_state,
            available=available,
            limit=limit,
            offset=offset,
        )


@router.get("/catalog/facets")
async def facets(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        version = await head(conn, "catalog")
        if not version:
            return {"vendors": [], "categories": []}
        return {
            "vendors": await many(
                conn,
                "SELECT vendor,count(*) AS count FROM catalog_offers WHERE import_id=%s GROUP BY vendor ORDER BY vendor",
                (version["id"],),
            ),
            "categories": await many(
                conn,
                """SELECT c.category_id,c.name,c.parent_id,count(*) AS count FROM catalog_categories c
                JOIN catalog_offers o USING(import_id,category_id) WHERE c.import_id=%s GROUP BY c.category_id,c.name,c.parent_id ORDER BY c.name""",
                (version["id"],),
            ),
        }


@router.get("/catalog/items/{offer_id}")
async def item(offer_id: str, request: Request, version: UUID | None = None):
    await staff(request)
    async with pool.connection() as conn:
        current = await head(conn, "catalog")
        chosen = version or (current["id"] if current else None)
        row = await one(
            conn,
            "SELECT "
            + CATALOG_SUMMARY
            + ",o.attributes,o.params,o.description,o.source_data,o.price_raw,o.currency_raw,c.name AS category_name FROM catalog_offers o LEFT JOIN catalog_categories c USING(import_id,category_id) WHERE o.import_id=%s AND offer_id=%s",
            (chosen, offer_id),
        )
        if not row:
            error(404, "not_found", "Предложение не найдено в этой версии.")
        row["current"] = bool(current and current["id"] == chosen)
        row["provenance"] = await one(
            conn,
            "SELECT source_sha256,source_metadata,stats FROM import_runs WHERE id=%s",
            (chosen,),
        )
        return row


@router.get("/knowledge/search")
async def knowledge_search(
    request: Request,
    q: str = Query("", max_length=200),
    product: Literal["store", "lk", "id", "all"] = "store",
    audience: Literal["buyer", "customer", "org_admin"] | None = None,
    limit: int = Query(24, ge=1, le=100),
    offset: int = Query(0, ge=0, le=10000),
):
    await staff(request)
    async with pool.connection() as conn:
        return await search_knowledge(
            conn, q, product=product, audience=audience, limit=limit, offset=offset
        )


@router.get("/knowledge/sources")
async def knowledge_sources(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        return await many(
            conn,
            """SELECT d.*,s.state,s.reason FROM knowledge_documents d JOIN knowledge_sources s USING(source_id)
            JOIN data_heads h ON h.import_id=d.import_id AND h.kind='knowledge' ORDER BY d.product,d.title""",
        )


class SourceState(BaseModel):
    state: Literal["published", "revoked"]
    reason: str = Field(default="", max_length=500)


@router.post("/knowledge/sources/{source_id}/state")
async def set_source_state(source_id: str, data: SourceState, request: Request):
    actor = await admin(request)
    async with pool.connection() as conn:
        if await one(conn, "SELECT id FROM knowledge_candidates WHERE source_id=%s", (source_id,)):
            error(409, "curated", "Используйте одобрение или отзыв Q&A.")
        row = await one(
            conn,
            "UPDATE knowledge_sources SET state=%s,reason=%s,state_changed_at=now(),state_changed_by=%s WHERE source_id=%s RETURNING source_id",
            (data.state, data.reason, actor["id"], source_id),
        )
        if not row:
            error(404, "not_found", "Источник не найден.")
        await conn.execute(
            "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,'knowledge.state_changed',%s)",
            (
                actor["id"],
                Jsonb({"source_id": source_id, "state": data.state, "reason": data.reason}),
            ),
        )
    return {"ok": True}
