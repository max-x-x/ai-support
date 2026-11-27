"""Fetch only the new project's fixed public sources; no model calls."""

import argparse
import json
import time

from check_agent_live import ROOT, Browser


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--kind", choices=["catalog", "knowledge", "all"], default="all"
    )
    args = parser.parse_args()
    kinds = ("catalog", "knowledge") if args.kind == "all" else (args.kind,)
    staff = Browser()
    account = next(
        a
        for a in json.loads((ROOT / ".runtime/accounts.json").read_text())
        if a["role"] == "admin"
    )
    staff.request(
        "/staff/login", {"email": account["email"], "password": account["password"]}
    )
    staff.csrf = staff.request("/staff/session")["csrf"]
    before = staff.request("/staff/updates")
    started = []
    for kind in kinds:
        result = staff.request(f"/staff/updates/{kind}/run", {})
        started.append(result)
    (ROOT / "artifacts/phase6/update-start.json").write_text(
        json.dumps({"before": before, "started": started}, ensure_ascii=False, indent=2)
    )
    deadline = time.monotonic() + 420
    while time.monotonic() < deadline:
        state = staff.request("/staff/updates")
        latest = [next(j for j in state["jobs"] if j["kind"] == k) for k in kinds]
        if all(j["status"] in ("succeeded", "unchanged", "failed") for j in latest):
            break
        time.sleep(2)
    (ROOT / "artifacts/phase6/update-result.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2)
    )
    print(
        json.dumps(
            [
                {
                    k: j[k]
                    for k in (
                        "id",
                        "kind",
                        "status",
                        "error_code",
                        "checked_at",
                        "import_id",
                        "stats",
                    )
                }
                for j in latest
            ],
            ensure_ascii=False,
            indent=2,
        ),
        flush=True,
    )
    if any(j["status"] not in ("succeeded", "unchanged") for j in latest):
        raise SystemExit(
            "Source check was not successful; previous active versions remain available."
        )


if __name__ == "__main__":
    main()
