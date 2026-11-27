"""Thin channel router. No ownership, sales, knowledge or prompt logic."""

from .channels import InboundEvent, adapters
from .db import one, pool
from .domain import append_message
from .security import error


async def ingest(event: InboundEvent):
    adapter = adapters.get(event.channel)
    if not adapter:
        error(422, "unknown_channel", "Канал не подключён.")
    event = adapter.normalize(event)
    async with pool.connection() as conn:
        binding = await one(
            conn,
            """SELECT conversation_id FROM channel_bindings
            WHERE channel=%s AND account_id=%s AND external_thread_id=%s""",
            (event.channel, event.account_id, event.external_thread_id),
        )
    if not binding:
        error(404, "unknown_binding", "Диалог канала не найден.")
    return await append_message(
        binding["conversation_id"],
        sender_key=event.sender_key,
        author_role="customer",
        author_label=event.sender_label,
        text=event.text,
        external_id=event.external_message_id,
    )


async def deliver(event, publish):
    return await adapters[event["channel"]].deliver(event, publish)
