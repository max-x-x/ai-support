"""Submit prepared snapshots through the local admin API. Never invokes a model."""

import argparse
import http.cookiejar
import json
from pathlib import Path
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("kind", choices=("catalog", "knowledge", "all"))
args = parser.parse_args()
port = next(
    line.split("=", 1)[1]
    for line in (ROOT / ".runtime/app.env").read_text().splitlines()
    if line.startswith("APP_PORT=")
)
assert port.isdigit()
base = "http://127.0.0.1:" + port
account = next(
    x
    for x in json.loads((ROOT / ".runtime/accounts.json").read_text())
    if x["role"] == "admin"
)
opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
)
csrf = ""


def call(path, body=None):
    request = urllib.request.Request(
        base + "/api/staff" + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Content-Type": "application/json",
            "Origin": base,
            "X-CSRF-Token": csrf,
        },
    )
    with opener.open(request, timeout=20) as response:
        return json.load(response)


session = call("/login", {"email": account["email"], "password": account["password"]})
csrf = session["csrf"]
try:
    ids = []
    for kind in ("catalog", "knowledge") if args.kind == "all" else (args.kind,):
        result = call("/imports/" + kind, {})
        ids.append(result["run"]["id"])
        print(
            json.dumps(
                {
                    "kind": kind,
                    "run_id": result["run"]["id"],
                    "duplicate": result["duplicate"],
                }
            ),
            flush=True,
        )
    deadline = time.monotonic() + 1200
    previous = None
    while time.monotonic() < deadline:
        rows = [r for r in call("/imports")["runs"] if r["id"] in ids]
        status = [
            {
                "kind": r["kind"],
                "status": r["status"],
                "progress": r["progress"],
                "active": r["active"],
                "error": r["error_code"],
            }
            for r in rows
        ]
        if status != previous:
            print(json.dumps(status), flush=True)
            previous = status
        if len(rows) == len(ids) and all(
            r["status"] in ("succeeded", "failed") for r in rows
        ):
            if any(r["status"] == "failed" for r in rows):
                raise SystemExit(1)
            print(
                json.dumps(
                    {r["kind"]: r["stats"] for r in rows}, ensure_ascii=False, indent=2
                ),
                flush=True,
            )
            break
        time.sleep(2)
    else:
        raise SystemExit(
            "Import is still running; inspect the Imports page. No cancellation was requested."
        )
finally:
    call("/logout", {})
