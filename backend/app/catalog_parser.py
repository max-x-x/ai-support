"""Bounded streaming YML reader. External DTDs/entities are never resolved."""

import gzip
import json
import re
import time
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from html import unescape
from pathlib import Path

from defusedxml.ElementTree import iterparse

from .content import canonical, safe_url, sha

MAX_BYTES = 1024 * 1024 * 1024
MAX_SECONDS = 900
UNKNOWN = {"", "другое или отсутствует", "не определено", "не определён", "не определен"}
LICENSE_FIELDS = {
    "version": "Версия",
    "term": "Срок действия",
    "type": "Тип лицензии",
    "program": "Лицензионная программа",
    "model": "Модель лицензирования",
    "organization": "Тип организации",
    "language": "Язык интерфейса",
    "platform": "Совместимая архитектура/платформа",
    "users": "К-во пользователей до",
    "nodes": "К-во узлов",
    "bundle": "Компоненты пакетов",
    "audience": "Пользователь",
}


class CatalogError(ValueError):
    pass


class BoundedReader:
    def __init__(self, stream, max_bytes=MAX_BYTES, max_seconds=MAX_SECONDS):
        self.stream, self.max_bytes, self.max_seconds = stream, max_bytes, max_seconds
        self.started, self.size = time.monotonic(), 0
        self.last_event_size = 0

    def read(self, size=-1):
        if time.monotonic() - self.started > self.max_seconds:
            raise CatalogError("time_limit")
        data = self.stream.read(min(size if size >= 0 else 65536, 65536))
        self.size += len(data)
        if self.size > self.max_bytes:
            raise CatalogError("size_limit")
        if self.size - self.last_event_size > 2 * 1024 * 1024:
            raise CatalogError("xml_text_limit")
        return data


def read_catalog(path: Path, *, max_bytes=MAX_BYTES, max_seconds=MAX_SECONDS):
    if path.stat().st_size > max_bytes:
        raise CatalogError("compressed_size_limit")
    with path.open("rb") as raw:
        compressed = raw.read(2) == b"\x1f\x8b"
        raw.seek(0)
        stream = gzip.GzipFile(fileobj=raw) if compressed else raw
        reader = BoundedReader(stream, max_bytes, max_seconds)
        parents = []
        offer_start_size = None
        seen_root = False
        try:
            for event, element in iterparse(
                reader,
                events=("start", "end"),
                forbid_dtd=False,
                forbid_entities=True,
                forbid_external=True,
            ):
                reader.last_event_size = reader.size
                if offer_start_size is not None and reader.size - offer_start_size > 512000:
                    raise CatalogError("offer_size_limit")
                if event == "start":
                    parents.append(element)
                    if element.tag == "offer":
                        offer_start_size = reader.size
                    if not seen_root:
                        if element.tag != "yml_catalog":
                            raise CatalogError("not_yml_catalog")
                        seen_root = True
                        yield (
                            "metadata",
                            {
                                "catalog_date": element.get("date"),
                                "format": "gzip+xml" if compressed else "xml",
                            },
                        )
                    if len(parents) > 32:
                        raise CatalogError("xml_depth_limit")
                    continue
                if (
                    element.tag == "category"
                    and len(parents) > 1
                    and parents[-2].tag == "categories"
                ):
                    yield (
                        "category",
                        {
                            "category_id": element.get("id"),
                            "parent_id": element.get("parentId"),
                            "name": (element.text or "").strip(),
                        },
                    )
                    parents[-2].remove(element)
                elif element.tag == "offer" and len(parents) > 1 and parents[-2].tag == "offers":
                    if sum(len(x.text or "") for x in element) > 256000:
                        raise CatalogError("offer_size_limit")
                    yield "offer", parse_offer(element)
                    parents[-2].remove(element)
                    offer_start_size = None
                elif len(parents) > 1 and not any(p.tag == "offer" for p in parents):
                    parents[-2].remove(element)
                parents.pop()
        finally:
            if compressed:
                stream.close()


def parse_offer(element):
    fields = {child.tag: (child.text or "").strip() for child in element if child.tag != "param"}
    offer_id, name = (element.get("id") or "").strip(), fields.get("name", "")
    if not offer_id or not name or len(offer_id) > 200 or len(name) > 4000:
        raise CatalogError("missing_or_oversized_identity")
    params = [
        {"name": p.get("name", ""), "value": (p.text or "").strip(), "unit": p.get("unit")}
        for p in element.findall("param")
    ]
    attributes = defaultdict(list)
    for p in params:
        attributes[p["name"]].append(None if canonical(p["value"]) in UNKNOWN else p["value"])
    flags = []
    group_id = element.get("group_id") or fields.get("group_id") or None
    if (
        element.get("group_id")
        and fields.get("group_id")
        and element.get("group_id") != fields["group_id"]
    ):
        flags.append("group_conflict")
    raw_price = fields.get("price")
    price, price_state = None, "missing"
    if raw_price:
        try:
            parsed = Decimal(raw_price)
            if (
                not parsed.is_finite()
                or parsed < 0
                or parsed >= Decimal("1e18")
                or parsed.as_tuple().exponent < -4
            ):
                raise InvalidOperation
            price, price_state = parsed, "positive" if parsed > 0 else "zero"
        except InvalidOperation:
            price_state = "invalid"
    available = {"true": True, "false": False}.get(element.get("available"))
    currency_raw = fields.get("currencyId", "")
    currency = {"RUR": "RUB", "RUB": "RUB", "USD": "USD", "EUR": "EUR"}.get(currency_raw)
    url = safe_url(fields.get("url", ""))
    if not url:
        flags.append("invalid_url")
    if not currency:
        flags.append("unknown_currency")
    if price_state == "positive" and available is False:
        flags.append("price_without_availability")
    if any(v is None for values in attributes.values() for v in values):
        flags.append("unknown_attributes")
    license_data = {
        key: attributes[source] for key, source in LICENSE_FIELDS.items() if source in attributes
    }
    # Classification is backed by explicit words, never a guessed product equivalence.
    evidence = " ".join([name] + [str(v) for v in attributes.get("Тип лицензии", []) if v])
    normalized = canonical(evidence)
    renewal = bool(re.search(r"продлен|продлён|renewal|renew\b", normalized))
    upgrade = bool(re.search(r"апгрейд|upgrade|повышение версии", normalized))
    full = any(
        v and re.search(r"полная версия|новая лицензия", canonical(v))
        for v in attributes.get("Тип лицензии", [])
    )
    kind = "renewal" if renewal else "upgrade" if upgrade else "new" if full else "unknown"
    if (renewal and upgrade) or (full and (renewal or upgrade)):
        kind = "unknown"
        flags.append("license_kind_conflict")
    license_data["classification_evidence"] = {
        "name": name,
        "type": attributes.get("Тип лицензии", []),
    }
    raw_type = next((v for v in attributes.get("Тип продукта", []) if v), "")
    product_type = {"софт": "software", "электроника": "hardware"}.get(
        canonical(raw_type), "unknown"
    )
    description = unescape(re.sub(r"<[^>]*>", " ", fields.get("description", "")))
    description = " ".join(description.split())
    search_text = " ".join(
        [name, fields.get("vendor", ""), fields.get("vendorCode", "")]
        + [v for values in attributes.values() for v in values if v]
    )
    source_data = {"attributes": dict(element.attrib), "fields": fields}
    return {
        "offer_id": offer_id,
        "product_key": "group:" + group_id if group_id else "offer:" + offer_id,
        "group_id": group_id,
        "category_id": fields.get("categoryId") or None,
        "name": name,
        "name_normalized": canonical(name),
        "name_hash": sha(canonical(name)),
        "vendor": fields.get("vendor", ""),
        "vendor_code": fields.get("vendorCode", ""),
        "vendor_code_normalized": canonical(fields.get("vendorCode", "")),
        "product_type": product_type,
        "url": url,
        "price": price,
        "price_raw": raw_price,
        "price_state": price_state,
        "currency": currency,
        "currency_raw": currency_raw,
        "available": available,
        "needs_confirmation": price_state != "positive"
        or available is not True
        or not currency
        or not url
        or "license_kind_conflict" in flags,
        "license_kind": kind,
        "license": license_data,
        "params": params,
        "attributes": dict(attributes),
        "description": description,
        "source_data": source_data,
        "flags": flags,
        "content_hash": sha(json.dumps([source_data, params], ensure_ascii=False, sort_keys=True)),
        "search_text": search_text,
    }
