"""Server-side queue filtering with bounded keyset pagination."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request

from .db import many, pool
from .security import error, staff

router = APIRouter(prefix="/api/staff")


@router.get("/conversations")
async def queue(
    request: Request,
    filter: Literal["all", "waiting", "mine", "bot", "closed"] = "all",
    q: str = Query("", max_length=200),
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = Query(None, max_length=160),
):
    actor = await staff(request)
    clauses, params = ["c.last_message_seq>0"], []
    statuses = {
        "waiting": "waiting_for_manager",
        "mine": "manager_active",
        "bot": "bot_active",
        "closed": "closed",
    }
    if filter in statuses:
        clauses.append("c.status=%s")
        params.append(statuses[filter])
    if filter == "mine":
        clauses.append("c.owner_id=%s")
        params.append(actor["id"])
    if q.strip():
        clauses.append("strpos(lower(concat_ws(' ',c.subject,s.display_name,m.body)),lower(%s))>0")
        params.append(q.strip())
    if cursor:
        try:
            timestamp, identifier = cursor.split("|", 1)
            timestamp = datetime.fromisoformat(timestamp)
            if timestamp.utcoffset() is None:
                raise ValueError("timezone required")
            identifier = UUID(identifier)
        except (ValueError, OverflowError):
            error(422, "cursor", "Некорректная страница очереди. Вернитесь в начало.")
        clauses.append("(c.updated_at,c.id)<(%s,%s)")
        params.extend((timestamp, identifier))
    async with pool.connection() as conn:
        rows = await many(
            conn,
            f"""SELECT c.*,s.display_name AS customer_name,u.display_name AS owner_name,m.body AS last_message
            FROM conversations c JOIN client_sessions s ON s.id=c.customer_id
            LEFT JOIN staff_users u ON u.id=c.owner_id
            LEFT JOIN messages m ON m.conversation_id=c.id AND m.seq=c.last_message_seq
            WHERE {" AND ".join(clauses)} ORDER BY c.updated_at DESC,c.id DESC LIMIT %s""",
            (*params, limit + 1),
        )
    items = rows[:limit]
    last = items[-1] if items else None
    return {
        "items": items,
        "next_cursor": f"{last['updated_at'].isoformat()}|{last['id']}"
        if len(rows) > limit
        else None,
    }
