"""Human-reviewed Q&A publications, independent of external knowledge import heads."""

import re
from html import escape
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .content import chunks, sha
from .db import many, one, pool
from .security import error, staff

router = APIRouter()
# Heuristics are a first pass only. Publication always requires a human privacy/generalization review.
CONTACT = re.compile(r"https?://\S+|[\w.+-]+@[\w.-]+\.[a-zа-я]{2,}|(?:\+?\d[\d\s().-]{7,}\d)", re.I)
COMMERCIAL = re.compile(
    r"\b\d[\d\s.,]*\s*(?:₽|руб|usd|eur|%|дн|дней|час)|\b(?:для вас|индивидуальн|постоплат|отсрочк|банковск|расч[её]тный сч[её]т)\w*",
    re.I,
)


def pre_redact(text, labels):
    text = CONTACT.sub("[контакт или реквизиты удалены]", text)
    text = COMMERCIAL.sub("[индивидуальные условия удалены]", text)
    text = re.sub(r"\b(?:ООО|АО|ПАО|ИП)\s+[«\"][^»\"]+[»\"]", "[организация удалена]", text)
    for label in labels:
        if label and len(label) > 2:
            text = re.sub(re.escape(label), "[имя удалено]", text, flags=re.I)
    return text.strip()


async def seed_candidate(conn, c, message_id, actor_id, text):
    question = await one(
        conn,
        "SELECT body FROM messages WHERE conversation_id=%s AND author_role='customer' ORDER BY seq DESC LIMIT 1",
        (c["id"],),
    )
    if not question:
        return
    labels = await one(
        conn,
        "SELECT s.display_name,u.display_name AS manager FROM client_sessions s JOIN staff_users u ON u.id=%s WHERE s.id=%s",
        (actor_id, c["customer_id"]),
    )
    labels = list(labels.values()) if labels else []
    candidate = {
        "question": pre_redact(question["body"], labels)[:300],
        "answer": pre_redact(text, labels)[:3000],
    }
    row = await one(
        conn,
        """INSERT INTO knowledge_candidates(id,conversation_id,message_id,author_id,question,answer)
        VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(message_id) DO NOTHING RETURNING *""",
        (uuid4(), c["id"], message_id, actor_id, candidate["question"], candidate["answer"]),
    )
    if row:
        await review_event(conn, row, actor_id, "created")


async def review_event(conn, row, actor_id, action):
    await conn.execute(
        "INSERT INTO knowledge_reviews(candidate_id,revision,action,actor_id,content) VALUES(%s,%s,%s,%s,%s)",
        (
            row["id"],
            row["revision"],
            action,
            actor_id,
            Jsonb({k: row[k] for k in ("question", "answer", "product", "audience", "state")}),
        ),
    )
    await conn.execute(
        "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,%s,%s)",
        (
            actor_id,
            "knowledge.review_" + action,
            Jsonb({"candidate_id": str(row["id"]), "revision": row["revision"]}),
        ),
    )


@router.get("/api/staff/knowledge/review")
async def candidates(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        return await many(
            conn,
            "SELECT k.*,u.display_name AS author FROM knowledge_candidates k JOIN staff_users u ON u.id=k.author_id ORDER BY k.updated_at DESC LIMIT 100",
        )


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(ge=1)
    question: str = Field(min_length=10, max_length=300)
    answer: str = Field(min_length=20, max_length=3000)
    product: Literal["store", "lk", "id"]
    audience: Literal["buyer", "customer", "org_admin"]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    privacy_reviewed: bool = False
    general_knowledge: bool = False


async def editable(conn, cid, actor, expected, admin_only=False):
    if admin_only and actor["role"] != "admin":
        error(403, "role", "Публикация и отзыв доступны администратору.")
    row = await one(conn, "SELECT * FROM knowledge_candidates WHERE id=%s FOR UPDATE", (cid,))
    if not row:
        error(404, "candidate", "Кандидат не найден.")
    if actor["role"] != "admin" and row["author_id"] != actor["id"]:
        error(403, "role", "Редактировать можно только свой кандидат.")
    if row["revision"] != expected:
        error(409, "revision", "Кандидат уже изменился. Обновите список.")
    return row


@router.post("/api/staff/knowledge/review/{cid}/edit")
async def edit_candidate(cid: UUID, data: Edit, request: Request):
    actor = await staff(request, True)
    async with pool.connection() as conn:
        row = await editable(conn, cid, actor, data.expected_revision)
        if row["state"] == "published" and actor["role"] != "admin":
            error(403, "role", "Опубликованный материал редактирует администратор.")
        row = await one(
            conn,
            """UPDATE knowledge_candidates SET question=%s,answer=%s,product=%s,audience=%s,
            state='draft',revision=revision+1,updated_at=now() WHERE id=%s RETURNING *""",
            (data.question, data.answer, data.product, data.audience, cid),
        )
        if row["source_id"]:
            await conn.execute(
                "UPDATE knowledge_sources SET state='revoked' WHERE source_id=%s",
                (row["source_id"],),
            )
        await review_event(conn, row, actor["id"], "edited")
        return row


@router.post("/api/staff/knowledge/review/{cid}/publish")
async def publish(cid: UUID, data: Decision, request: Request):
    actor = await staff(request, True)
    async with pool.connection() as conn:
        row = await editable(conn, cid, actor, data.expected_revision, True)
        if row["state"] != "draft" or not data.privacy_reviewed or not data.general_knowledge:
            error(
                409, "review", "Нужен черновик и явное подтверждение обезличивания и общих условий."
            )
        combined = row["question"] + "\n" + row["answer"]
        if (
            len(row["question"]) < 10
            or len(row["answer"]) < 20
            or CONTACT.search(combined)
            or COMMERCIAL.search(combined)
            or re.search(r"\[(?:контакт|индивидуальные|имя|организация)", combined)
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", combined)
        ):
            error(
                422,
                "privacy",
                "Уберите контакты, реквизиты, цены, индивидуальные условия и маркеры удаления. Сформулируйте общий ответ.",
            )
        version, source_id = uuid4(), row["source_id"] or sha("curated:" + str(cid))
        url = f"/api/knowledge/articles/{cid}"
        content_hash = sha(combined)
        await conn.execute(
            """INSERT INTO import_runs(id,kind,source_key,source_sha256,parser_version,source_metadata,status,requested_by,finished_at,stats)
            VALUES(%s,'knowledge',%s,%s,1,%s,'succeeded',%s,now(),%s)""",
            (
                version,
                "curated:" + str(cid),
                sha(str(cid) + str(row["revision"]) + content_hash),
                Jsonb({"kind": "reviewed_qa", "candidate_id": str(cid)}),
                actor["id"],
                Jsonb({"documents": 1, "chunks": len(list(chunks(row["answer"])))}),
            ),
        )
        await conn.execute(
            """INSERT INTO knowledge_sources(source_id,url) VALUES(%s,%s)
            ON CONFLICT(source_id) DO UPDATE SET state='published',state_changed_at=now(),state_changed_by=%s,reason=''""",
            (source_id, url, actor["id"]),
        )
        await conn.execute(
            """INSERT INTO knowledge_documents(import_id,source_id,title,url,product,audience,fetched_at,content_hash,html_sha256,links)
            VALUES(%s,%s,%s,%s,%s,%s,now(),%s,%s,'[]')""",
            (
                version,
                source_id,
                row["question"],
                url,
                row["product"],
                row["audience"],
                content_hash,
                content_hash,
            ),
        )
        for i, body in enumerate(chunks(row["answer"])):
            h = sha(body)
            await conn.execute(
                """INSERT INTO knowledge_chunks(import_id,chunk_id,source_id,position,heading,body,url,content_hash,title)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    version,
                    sha(source_id + str(i) + h),
                    source_id,
                    i,
                    row["question"],
                    body,
                    url,
                    h,
                    row["question"],
                ),
            )
        row = await one(
            conn,
            "UPDATE knowledge_candidates SET source_id=%s,publication_id=%s,state='published',revision=revision+1,updated_at=now() WHERE id=%s RETURNING *",
            (source_id, version, cid),
        )
        await review_event(conn, row, actor["id"], "published")
        return row


@router.post("/api/staff/knowledge/review/{cid}/revoke")
async def revoke(cid: UUID, data: Decision, request: Request):
    actor = await staff(request, True)
    async with pool.connection() as conn:
        row = await editable(conn, cid, actor, data.expected_revision, True)
        row = await one(
            conn,
            "UPDATE knowledge_candidates SET state='revoked',revision=revision+1,updated_at=now() WHERE id=%s RETURNING *",
            (cid,),
        )
        if row["source_id"]:
            await conn.execute(
                "UPDATE knowledge_sources SET state='revoked',state_changed_by=%s,state_changed_at=now() WHERE source_id=%s",
                (actor["id"], row["source_id"]),
            )
        await review_event(conn, row, actor["id"], "revoked")
        return row


@router.get("/api/staff/knowledge/review/{cid}/history")
async def history(cid: UUID, request: Request):
    await staff(request)
    async with pool.connection() as conn:
        return await many(
            conn,
            "SELECT r.*,u.display_name AS author FROM knowledge_reviews r JOIN staff_users u ON u.id=r.actor_id WHERE candidate_id=%s ORDER BY revision DESC",
            (cid,),
        )


@router.get("/api/knowledge/articles/{cid}", response_class=HTMLResponse)
async def public_article(cid: UUID):
    async with pool.connection() as conn:
        row = await one(
            conn,
            "SELECT question,answer,product,audience,revision FROM knowledge_candidates WHERE id=%s AND state='published'",
            (cid,),
        )
        if not row:
            error(404, "article", "Материал недоступен.")
    return (
        '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Проверенные знания Softline</title><body><main><h1>'
        + escape(row["question"])
        + "</h1>"
        + "".join("<p>" + escape(p) + "</p>" for p in row["answer"].split("\n"))
        + f"<footer>Одобрено редактором. Версия {row['revision']}. Продукт: {escape(row['product'])}.</footer></main></body></html>"
    )
