"""Deterministic source text helpers; no model, no inherited company code."""

import hashlib
import re
import unicodedata
from urllib.parse import urlsplit


def sha(value: str | bytes) -> str:
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def canonical(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def safe_url(value: str) -> str | None:
    try:
        parts = urlsplit(value)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.port not in (None, 443)
            or re.search(r"(?:^|/)undefined(?:/|$)", parts.path)
        ):
            return None
        return value
    except ValueError:
        return None


def chunks(text: str, limit: int = 1800):
    """Split at paragraph/line/word boundaries without dropping characters."""
    text = text.strip()
    while len(text) > limit:
        boundary = max(text.rfind("\n", limit // 2, limit), text.rfind(" ", limit // 2, limit))
        boundary = boundary if boundary > 0 else limit
        yield text[:boundary].strip()
        text = text[boundary:].lstrip()
    if text:
        yield text
