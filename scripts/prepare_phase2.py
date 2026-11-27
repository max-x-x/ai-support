"""Stage only the supplied catalogue and collected public KB for the local worker."""

import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / ".runtime/imports"
TARGET.mkdir(parents=True, exist_ok=True, mode=0o755)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stage(path, suffix):
    checksum = digest(path)
    name = checksum + suffix
    destination = TARGET / name
    if not destination.exists():
        temporary = TARGET / (name + ".tmp")
        shutil.copyfile(path, temporary)
        temporary.chmod(0o444)
        temporary.replace(destination)
    if digest(destination) != checksum:
        raise ValueError("Staged snapshot checksum mismatch")
    return {"filename": name, "sha256": checksum, "bytes": path.stat().st_size}


catalog = ROOT / "data/raw/2026-11-26/catalog.xml"
manifest = json.loads((ROOT / "data/manifest.json").read_text())
record = next(x for x in manifest["files"] if x["path"].endswith("/catalog.xml"))
if digest(catalog) != record["sha256"]:
    raise ValueError("Provided catalogue no longer matches phase 0 snapshot")
knowledge = ROOT / "data/raw/2026-11-27/knowledge/snapshot.json"
kb = json.loads(knowledge.read_text())
sources = {
    "catalog": {
        **stage(catalog, ".xml"),
        "source_key": "organizer-catalog",
        "label": "Каталог организаторов · 25.11.2026",
        "catalog_date": manifest["catalog_date"],
        "source_url": "https://drive.google.com/file/d/"
        + record["source_id"]
        + "/view",
        "snapshot": True,
    },
    "knowledge": {
        **stage(knowledge, ".json"),
        "source_key": "softline-public-kb",
        "label": "FAQ Store, ЛК и Softline ID",
        "collected_at": kb["collected_at"],
        "articles": len(kb["articles"]),
        "scope": kb["scope"],
    },
}
temporary = TARGET / "sources.json.tmp"
temporary.write_text(json.dumps(sources, ensure_ascii=False, indent=2))
temporary.chmod(0o444)
temporary.replace(TARGET / "sources.json")
print(
    json.dumps(
        {
            kind: {"sha256": v["sha256"], "bytes": v["bytes"]}
            for kind, v in sources.items()
        },
        indent=2,
    )
)
