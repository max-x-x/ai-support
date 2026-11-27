"""Version-bound, source-grounded retrieval. No LLM and no hidden substitutions."""

from .content import canonical, sha
from .db import many, one

CATALOG_SUMMARY = """o.offer_id,o.product_key,o.group_id,o.name,o.vendor,o.vendor_code,o.product_type,o.url,
    o.price::text AS price,o.price_state,o.currency,o.available,o.needs_confirmation,o.license_kind,
    o.license,o.flags,o.category_id,o.content_hash,o.import_id AS version"""


async def head(conn, kind):
    return await one(
        conn,
        """SELECT r.id,r.source_sha256,r.source_metadata,r.stats,h.activated_at
        FROM data_heads h JOIN import_runs r ON r.id=h.import_id WHERE h.kind=%s AND r.status='succeeded'""",
        (kind,),
    )


async def search_catalog(
    conn,
    query="",
    *,
    vendor=None,
    category=None,
    product_type=None,
    license_kind=None,
    price_state=None,
    available=None,
    limit=24,
    offset=0,
):
    version = await head(conn, "catalog")
    if not version:
        return {"version": None, "items": [], "total": 0}
    q = canonical(query)
    where = ["o.import_id=%s"]
    args = [version["id"]]
    if q:
        where.append(
            "(o.offer_id=%s OR o.vendor_code_normalized=%s OR o.name_hash=%s OR o.search_vector @@ query.ts)"
        )
        args.extend([q, q, sha(q)])
    for key, value in [
        ("vendor", vendor),
        ("product_type", product_type),
        ("license_kind", license_kind),
        ("price_state", price_state),
        ("available", available),
    ]:
        if value is not None:
            where.append("o." + key + "=%s")
            args.append(value)
    if category:
        where.append("o.category_id IN (SELECT category_id FROM descendants)")
    # UNION (not UNION ALL) also bounds traversal if a source contains a category cycle.
    sql = (
        """WITH RECURSIVE descendants AS (
        SELECT category_id FROM catalog_categories WHERE import_id=%s AND category_id=%s
        UNION SELECT c.category_id FROM catalog_categories c JOIN descendants p ON c.parent_id=p.category_id WHERE c.import_id=%s),
        query AS (SELECT websearch_to_tsquery('russian',%s) || websearch_to_tsquery('simple',%s) AS ts)
        SELECT """
        + CATALOG_SUMMARY
        + """, count(*) OVER() AS total,
        CASE WHEN o.offer_id=%s THEN 'offer_id' WHEN o.vendor_code_normalized=%s AND %s<>'' THEN 'vendor_code'
            WHEN o.name_hash=%s THEN 'exact_name' ELSE 'lexical' END AS match_type
        FROM catalog_offers o CROSS JOIN query WHERE """
        + " AND ".join(where)
        + """
        ORDER BY (o.offer_id=%s) DESC,(o.vendor_code_normalized=%s AND %s<>'') DESC,(o.name_hash=%s) DESC,
        ts_rank_cd(o.search_vector,query.ts) DESC,o.offer_id LIMIT %s OFFSET %s"""
    )
    rows = await many(
        conn,
        sql,
        [
            version["id"],
            category,
            version["id"],
            q,
            q,
            q,
            q,
            q,
            sha(q),
            *args,
            q,
            q,
            q,
            sha(q),
            limit,
            offset,
        ],
    )
    total = rows[0]["total"] if rows else 0
    for row in rows:
        row.pop("total")
    return {"version": version, "items": rows, "total": total, "limit": limit, "offset": offset}


async def search_knowledge(conn, query="", *, product="store", audience=None, limit=24, offset=0):
    version = await head(conn, "knowledge")
    q = canonical(query)
    where = [
        "(c.import_id=%s OR EXISTS(SELECT 1 FROM knowledge_candidates k WHERE k.publication_id=c.import_id AND k.source_id=c.source_id AND k.state='published'))",
        "s.state='published'",
    ]
    args = [version["id"] if version else None]
    if q:
        where.append("c.search_vector @@ query.ts")
    if product != "all":
        where.append("d.product=%s")
        args.append(product)
    if audience:
        where.append("d.audience=%s")
        args.append(audience)
    rows = await many(
        conn,
        """WITH query AS (SELECT websearch_to_tsquery('russian',%s) || websearch_to_tsquery('simple',%s) AS ts)
        SELECT c.chunk_id,c.source_id,c.heading,c.body,c.url,c.content_hash,c.import_id AS version,
            d.title,d.product,d.audience,d.fetched_at,d.html_sha256,count(*) OVER() AS total
        FROM knowledge_chunks c JOIN knowledge_documents d USING(import_id,source_id)
        JOIN knowledge_sources s USING(source_id) CROSS JOIN query WHERE """
        + " AND ".join(where)
        + """
        ORDER BY ts_rank_cd(c.search_vector,query.ts) DESC,d.title,c.position LIMIT %s OFFSET %s""",
        [q, q, *args, limit, offset],
    )
    total = rows[0]["total"] if rows else 0
    for row in rows:
        row.pop("total")
    return {"version": version, "items": rows, "total": total, "limit": limit, "offset": offset}
