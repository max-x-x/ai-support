#!/usr/bin/env python3
"""Freeze only explicitly listed, user-provided Softline inputs. No network."""

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG_SHA = "27eaec9e77942c61d58b3c04dcaa8991c707dc0fcb64a6442a7408d9908cb148"
INPUTS = [
    ("catalog-download.bin", "catalog.xml", "1UHi-oE_ZGsiCMAZVbIBdclkl6G6Uq9Ue"),
    ("chats.zip", "chats.zip", "1Jp_q2jaci7hN8QEDto6IVcWscRUEdAYH"),
    ("chat-records.json", "chat-records.json", "derived-from-chats.zip"),
    ("quote-template.pdf", "quote-template.pdf", "1V2rOzBAQuI7TUZLRUcPmouM2AOp8L-H5"),
    ("task-slides.pdf", "task-slides.pdf", "1NgXlOYoYbprrywMabNI4S1J3ak-7-IQH"),
]
ATTACHMENTS = [
    ("промпт (1).md", "requirements-original.md"),
    ("ИИ-агент поддержки.docx", "brief.docx"),
    ("ИИкузница_—_Агент поддержки.pptx", "brief.pptx"),
    ("ИИкузница_—_калькулятор_экономики_решения.xlsx", "economics.xlsx"),
    ("источники.md", "sources-original.md"),
    ("Softline Guideline 2025 (1).pdf", "brand-guideline.pdf"),
]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help="Existing local organizer download directory"
    )
    parser.add_argument(
        "--attachments",
        type=Path,
        help="Directory of the explicitly provided attachments",
    )
    args = parser.parse_args()
    os.umask(0o077)
    target = ROOT / "data/raw/2026-11-26"
    target.mkdir(parents=True, exist_ok=True)
    entries = []
    inputs = [
        (args.source / original, name, source_id)
        for original, name, source_id in INPUTS
    ]
    if args.attachments:
        inputs.extend(
            (args.attachments / original, name, "user-provided:" + original)
            for original, name in ATTACHMENTS
        )
    for src, name, source_id in inputs:
        dst = target / name
        sha = digest(src)
        if name == "catalog.xml" and sha != CATALOG_SHA:
            raise SystemExit(
                "Catalog differs from the audited snapshot; refusing to freeze"
            )
        if dst.exists():
            if digest(dst) != sha:
                raise SystemExit(
                    f"Existing snapshot differs: {name}; refusing overwrite"
                )
        else:
            temporary = dst.with_suffix(dst.suffix + ".partial")
            shutil.copyfile(src, temporary)
            if digest(temporary) != sha:
                temporary.unlink()
                raise SystemExit(f"Copy verification failed: {name}")
            temporary.replace(dst)
        dst.chmod(0o600)
        entries.append(
            {
                "path": str(dst.relative_to(ROOT)),
                "bytes": dst.stat().st_size,
                "sha256": sha,
                "source_id": source_id,
            }
        )
    records = json.loads((target / "chat-records.json").read_text())
    if len(records) != 495 or len({r["id"] for r in records}) != 495:
        raise SystemExit("Expected 495 unique provided records")
    manifest = {
        "schema_version": 1,
        "snapshot_date": "2026-11-26",
        "catalog_date": "2026-11-25T14:12:00",
        "chat_records": 495,
        "source_folder": "https://drive.google.com/drive/folders/1kxvQQf_vvg7ZsmX9dB6Qot8AM7lHgu2U",
        "privacy": "Raw inputs stay local and are excluded from Git and model requests.",
        "files": entries,
    }
    output = ROOT / "data/manifest.json"
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    output.chmod(0o644)
    print(
        f"Verified {len(entries)} local files; catalog checksum matches; 495 unique records."
    )


if __name__ == "__main__":
    main()
