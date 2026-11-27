"""Strict serialized browser origins for embedding permissions."""

import re
from urllib.parse import urlsplit


def valid_widget_origin(value: str) -> bool:
    try:
        u = urlsplit(value)
        if (
            not u.hostname
            or u.username
            or u.password
            or u.path
            or u.query
            or u.fragment
            or any(c.isspace() or c == "\\" for c in value)
        ):
            return False
        if u.scheme == "http":
            return (
                u.hostname in ("localhost", "127.0.0.1")
                and u.port is not None
                and 0 < u.port <= 65535
                and value == f"http://{u.hostname}:{u.port}"
            )
        if u.scheme != "https" or not re.fullmatch(
            r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*",
            u.hostname,
        ):
            return False
        suffix = f":{u.port}" if u.port not in (None, 443) else ""
        return u.port != 0 and len(u.hostname) <= 253 and value == f"https://{u.hostname}{suffix}"
    except ValueError:
        return False
