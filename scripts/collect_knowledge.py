"""Fetch an explicit, public Softline KB scope; no login, browser scripts or arbitrary URLs."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import urllib.request
from urllib.parse import urlsplit, urldefrag

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.content import sha
from app.knowledge_parser import extract_article
from bs4 import BeautifulSoup

TARGET = ROOT / "data/raw/2026-11-27/knowledge"
TARGET.mkdir(parents=True, exist_ok=True)
HEADERS = {"User-Agent": "SoftlineSupportLocalImport/0.2"}
ALLOWED_HOSTS = {"store.softline.ru", "docs.softline.com"}


class PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if (
            parts.scheme != "https"
            or parts.hostname not in ALLOWED_HOSTS
            or parts.username
            or parts.port not in (None, 443)
        ):
            raise ValueError("Redirect outside approved sources")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url):
    path = TARGET / (sha(url) + ".html")
    if path.exists():
        return path.read_bytes(), datetime.fromtimestamp(
            path.stat().st_mtime, timezone.utc
        ).isoformat()
    opener = urllib.request.build_opener(PublicRedirect())
    with opener.open(
        urllib.request.Request(url, headers=HEADERS), timeout=25
    ) as response:
        if "text/html" not in response.headers.get("Content-Type", ""):
            raise ValueError("Expected HTML")
        html = response.read(4 * 1024 * 1024 + 1)
        if len(html) > 4 * 1024 * 1024:
            raise ValueError("Page too large")
    path.write_bytes(html)
    path.chmod(0o600)
    return html, datetime.now(timezone.utc).isoformat()


def main():
    sources = [("https://store.softline.ru/delivery_info/", "store", "buyer")]
    lk_names = {
        "create-order",
        "invoices",
        "unpaid-invoices",
        "change-order",
        "closing-documents",
        "invoice-statuses",
        "view-statuses",
        "edo",
        "cancel-order",
        "order-contact",
        "fulfillment",
        "products-overview",
        "renewal",
        "trial-license",
        "create-lk",
        "login",
        "lk-password",
        "lk-email",
        "mailings-management",
    }
    id_names = {
        "about",
        "login",
        "password",
        "logout",
        "registration",
        "profile",
        "delete-user",
        "authorization-data",
        "change-password",
        "change-name",
        "change-user",
    }
    for product, names in [("lk", lk_names), ("id", id_names)]:
        index_url = "https://docs.softline.com/ru-ru/" + product
        html, _ = download(index_url)
        found = {
            a["href"]
            for a in BeautifulSoup(html, "html.parser").find_all("a", href=True)
        }
        for name in sorted(names):
            path = "/ru-ru/" + product + "/" + name
            if path not in found:
                raise ValueError("Expected source absent from public index: " + path)
            sources.append(("https://docs.softline.com" + path, product, "customer"))

    def collect(source):
        url, product, audience = source
        html, date = download(url)
        article = extract_article(html, url, product, audience, date)
        print(
            json.dumps(
                {
                    "url": url,
                    "chunks": len(article["chunks"]),
                    "characters": sum(len(c["text"]) for c in article["chunks"]),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        return article

    articles = list(ThreadPoolExecutor(max_workers=3).map(collect, sources))
    by_url = {a["url"].rstrip("/"): a for a in articles}
    for article in articles:
        for link in article["links"]:
            if not link["url"]:
                continue
            base, anchor = urldefrag(link["url"])
            target = by_url.get(base.rstrip("/"))
            if target:
                link["status"] = (
                    "ok"
                    if not anchor or anchor in target["anchors"]
                    else "anchor_unverified"
                )
    for article in articles:
        article.pop("anchors")
    snapshot = {
        "schema_version": 1,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "scope": "Store FAQ + customer LK and Softline ID; no OAuth/Payments/Allsoft",
        "articles": articles,
    }
    encoded = json.dumps(snapshot, ensure_ascii=False, indent=2).encode()
    target = TARGET / "snapshot.json"
    if target.exists():
        previous = json.loads(target.read_text())
        if (
            previous.get("articles") == articles
            and previous.get("scope") == snapshot["scope"]
        ):
            snapshot["collected_at"] = previous["collected_at"]
            encoded = json.dumps(snapshot, ensure_ascii=False, indent=2).encode()
    target.write_bytes(encoded)
    target.chmod(0o600)
    print(
        json.dumps(
            {
                "articles": len(articles),
                "chunks": sum(len(a["chunks"]) for a in articles),
                "sha256": sha(encoded),
                "snapshot": str(target),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
