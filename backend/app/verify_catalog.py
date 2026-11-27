"""Read-only, independent XML/DB reconciliation of the active local catalog."""

import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path

import psycopg
from defusedxml.ElementTree import iterparse
from psycopg.conninfo import conninfo_to_dict


def main():
    dsn = os.environ["DATABASE_URL"]
    target = conninfo_to_dict(dsn)
    if target.get("host") != "db" or target.get("dbname") != "support":
        raise RuntimeError("Verifier is restricted to the local Compose database")
    with psycopg.connect(dsn) as conn:
        version, metadata = conn.execute(
            "SELECT r.id,r.source_metadata FROM import_runs r JOIN data_heads h ON h.import_id=r.id WHERE h.kind='catalog'"
        ).fetchone()
        path = Path("/imports") / metadata["filename"]
        if path.resolve().parent != Path("/imports") or path.is_symlink():
            raise RuntimeError("Unexpected source path")
        with path.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        assert checksum == metadata["sha256"]
        with conn.cursor(name="reconciliation") as cursor:
            cursor.execute(
                """SELECT offer_id,name,url,price,price_raw,vendor_code,group_id,available,
                currency_raw,jsonb_array_length(params) FROM catalog_offers WHERE import_id=%s""",
                (version,),
            )
            stored = {row[0]: row[1:] for row in cursor}
        expected = len(stored)
        checked, mismatches = 0, []
        # Deliberately does not call the application parser or normalization helpers.
        parents = []
        for event, element in iterparse(
            path,
            events=("start", "end"),
            forbid_dtd=False,
            forbid_entities=True,
            forbid_external=True,
        ):
            if event == "start":
                parents.append(element)
                continue
            if element.tag == "offer":

                def value(tag, node=element):
                    return (node.findtext(tag) or "").strip()

                offer_id = element.get("id")
                raw_price = value("price")
                wanted = (
                    value("name"),
                    value("url"),
                    Decimal(raw_price) if raw_price else None,
                    raw_price or None,
                    value("vendorCode"),
                    element.get("group_id") or value("group_id") or None,
                    {"true": True, "false": False}.get(element.get("available")),
                    value("currencyId"),
                    len(element.findall("param")),
                )
                actual = stored.pop(offer_id, None)
                if actual != wanted:
                    mismatches.append(offer_id)
                checked += 1
                parents[-2].remove(element)
            elif len(parents) > 1 and not any(p.tag == "offer" for p in parents):
                parents[-2].remove(element)
            parents.pop()
        report = {
            "version": str(version),
            "source_sha256": checksum,
            "database_offers": expected,
            "xml_offers_checked": checked,
            "fields": [
                "offer_id",
                "name",
                "url",
                "price_decimal",
                "price_raw",
                "vendor_code",
                "group_id",
                "available",
                "currency_raw",
                "param_count",
            ],
            "mismatches": len(mismatches),
            "extra_database_offers": len(stored),
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if mismatches or stored or checked != expected:
            raise SystemExit("Catalog reconciliation failed")


if __name__ == "__main__":
    main()
