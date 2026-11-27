"""Plain-text alternative for adapters without cards; amounts stay server-owned."""

from decimal import Decimal
from uuid import UUID

from .config import settings
from .content import safe_url


def citation_url(value):
    # Only our exact published-article route may be resolved against the trusted origin.
    prefix = "/api/knowledge/articles/"
    if value.startswith(prefix):
        identifier = value.removeprefix(prefix)
        try:
            if str(UUID(identifier)) != identifier:
                return None
        except ValueError:
            return None
        settings.validate_public_base_url()
        return settings.public_base_url + value
    return safe_url(value)


def rub(value):
    return format(Decimal(str(value)), ",.2f").replace(",", " ").replace(".", ",")


def render_text(message):
    """Render a committed message only, never LLM/tool input or buyer details."""
    lines = [message["body"]]
    presentation = message.get("presentation") or {}
    quote = presentation.get("quote")
    if quote:
        lines.append("Предварительный расчёт по снимку каталога:")
        lines.extend(f"{item['quantity']} × {item['name']}" for item in quote["lines"])
        currency = quote["currency"]
        lines.extend(
            [
                f"До скидки: {rub(quote['subtotal'])} {currency}",
                f"Скидка {quote['discount_percent']}%: {rub(quote['discount_amount'])} {currency}",
                f"Итого: {rub(quote['total'])} {currency}",
                quote["notice"],
            ]
        )
    else:
        for item in presentation.get("offers", []):
            lines.append(item["name"])
            if item.get("price_state") == "positive":
                lines.append(f"Цена из снимка: {rub(item['price'])} {item['currency']}")
            else:
                lines.append("Цену необходимо уточнить у менеджера.")
            if item.get("needs_confirmation") or not item.get("available"):
                lines.append("Наличие и условия требуют подтверждения менеджером.")
    seen = set()
    for source in message.get("evidence") or []:
        url = citation_url(source.get("url") or "")
        if url and url not in seen:
            lines.append(f"Источник: {source.get('title') or 'Подробнее'} — {url}")
            seen.add(url)
    return "\n".join(lines)
