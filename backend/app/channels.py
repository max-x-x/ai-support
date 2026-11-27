"""ChannelAdapter v1: normalization, capabilities and durable delivery receipts."""

import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from .security import error


@dataclass(frozen=True)
class InboundEvent:
    channel: str
    account_id: str
    external_thread_id: str
    external_message_id: str
    text: str
    sender_key: str
    sender_label: str


@dataclass(frozen=True)
class Capabilities:
    text: bool = True
    attachments: bool = False
    editing: bool = False
    deletion: bool = False
    # Explicit opt-in: retries must deduplicate by the durable outbox ID.
    idempotent_delivery: bool = False


class ChannelAdapter(Protocol):
    name: str
    capabilities: Capabilities

    def normalize(self, event: InboundEvent) -> InboundEvent: ...
    async def deliver(self, event: dict, publish: Callable[[dict], Awaitable[int]]) -> dict: ...


class WebAdapter:
    name = "web"
    capabilities = Capabilities(idempotent_delivery=True)

    def normalize(self, event):
        text = unicodedata.normalize("NFC", event.text).strip()
        if not 1 <= len(text) <= 4000 or "\x00" in text:
            error(422, "invalid_message", "Сообщение должно содержать от 1 до 4000 символов.")
        return InboundEvent(**{**event.__dict__, "text": text})

    async def deliver(self, event, publish):
        event_id = await publish(event)
        return {"status": "accepted", "transport": self.name, "external_id": str(event_id)}


class FixtureAdapter(WebAdapter):
    """Non-public transport for contract tests, never registered in the HTTP API."""

    name = "fixture"


adapters: dict[str, ChannelAdapter] = {"web": WebAdapter()}
