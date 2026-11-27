"""Extract only the public article, retaining source headings, lists and tables."""

from urllib.parse import urldefrag, urljoin

from bs4 import BeautifulSoup, Tag

from .content import chunks, safe_url, sha


def extract_article(html: bytes, url: str, product: str, audience: str, fetched_at: str):
    soup = BeautifulSoup(html, "html.parser")
    selector = (
        ".b-page-content__column_left"
        if product == "store"
        else "article.article, .section-content.article"
    )
    content = soup.select_one(selector)
    if not content:
        raise ValueError("article_container_missing")
    for node in content.select("script,style,nav,form,button,svg,iframe,.breadcrumbs__outer"):
        node.decompose()
    title_tag = soup.find("h1") or soup.find("title")
    title = title_tag.get_text(" ", strip=True) if title_tag else ""
    if product != "store":
        title = soup.title.get_text(" ", strip=True).split(" — ")[0]
    links = []
    anchors = {str(n.get("id") or n.get("name")) for n in soup.select("[id],[name]")}
    for link in content.find_all("a", href=True):
        target = urljoin(url, link["href"])
        safe = safe_url(target)
        status = (
            "unverified"
            if safe
            else "contact"
            if target.startswith(("mailto:", "tel:"))
            else "invalid"
        )
        base, fragment = urldefrag(target)
        if safe and base.rstrip("/") == url.rstrip("/"):
            status = "ok" if not fragment or fragment in anchors else "anchor_unverified"
        links.append({"text": link.get_text(" ", strip=True), "url": safe, "status": status})
    sections = []
    heading, source_url, blocks = title, url, []

    def flush():
        if blocks:
            sections.append({"heading": heading, "url": source_url, "text": "\n\n".join(blocks)})
            blocks.clear()

    def walk(node):
        nonlocal heading, source_url
        if not isinstance(node, Tag):
            return
        if node.name in ("h1", "h2", "h3", "h4"):
            flush()
            heading = node.get_text(" ", strip=True)
            anchor = node.get("id") or (node.find("a", attrs={"id": True}) or {}).get("id")
            source_url = url + "#" + anchor if anchor else url
        elif node.name == "table":
            rows = [
                " | ".join(
                    cell.get_text(" ", strip=True)
                    for cell in row.find_all(["th", "td"], recursive=False)
                )
                for row in node.find_all("tr")
            ]
            if rows:
                blocks.append("\n".join(rows))
        elif node.name in ("ul", "ol"):
            navigation = node.find_all("a", href=True)
            if navigation and all(a["href"].startswith("#") for a in navigation):
                return
            lines = []
            for index, item in enumerate(node.find_all("li", recursive=False), 1):
                lines.append(
                    (str(index) + ". " if node.name == "ol" else "• ")
                    + item.get_text(" ", strip=True)
                )
            if lines:
                blocks.append("\n".join(lines))
        elif node.name in ("p", "pre", "blockquote"):
            text = node.get_text(" ", strip=True)
            if text:
                blocks.append(text)
        else:
            for child in node.children:
                walk(child)

    walk(content)
    flush()
    records = []
    for section in sections:
        for text in chunks(section["text"]):
            records.append(
                {
                    "heading": section["heading"],
                    "url": section["url"],
                    "text": text,
                    "content_hash": sha(text),
                }
            )
    if not title or sum(len(c["text"]) for c in records) < 40:
        raise ValueError("article_text_missing")
    return {
        "source_id": sha(url),
        "url": url,
        "title": title,
        "product": product,
        "audience": audience,
        "fetched_at": fetched_at,
        "html_sha256": sha(html),
        "content_hash": sha("\n".join(c["text"] for c in records)),
        "chunks": records,
        "links": links,
        "anchors": sorted(anchors),
    }
