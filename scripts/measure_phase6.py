"""One bounded synthetic conversation; rating is recorded after manual inspection."""

import argparse
import json
import subprocess
import time
from uuid import uuid4

from check_agent_live import ROOT, Browser

DEST = ROOT / "artifacts/phase6"
PROMPTS = [
    "Нужно предложение 19574 из вашего каталога: одна лицензия / один пакет. Покажите этот продукт и предварительный расчёт со скидкой 5%.",
    "Спасибо. Ещё подскажите, как получить закрывающие документы в личном кабинете Softline?",
]


def login():
    staff = Browser()
    a = next(
        a
        for a in json.loads((ROOT / ".runtime/accounts.json").read_text())
        if a["role"] == "admin"
    )
    staff.request("/staff/login", {"email": a["email"], "password": a["password"]})
    staff.csrf = staff.request("/staff/session")["csrf"]
    return staff


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorize-live", action="store_true")
    parser.add_argument("--record-outcome", choices=["resolved", "not_resolved"])
    args = parser.parse_args()
    staff = login()
    if args.record_outcome:
        pilot = json.loads((DEST / "pilot-conversation.json").read_text())
        c = staff.request("/staff/conversations/" + pilot["conversation"]["id"])
        # This is a synthetic test customer. Reuse its own saved local cookie only.
        import http.cookiejar
        import urllib.request

        client = Browser()
        jar = http.cookiejar.MozillaCookieJar(
            str(ROOT / ".runtime/phase6-customer.cookies")
        )
        jar.load(ignore_discard=True, ignore_expires=True)
        client.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar)
        )
        client.csrf = client.request("/client/session")["csrf"]
        client.request(
            f"/client/conversations/{c['id']}/outcome",
            {
                "request_id": str(uuid4()),
                "outcome": args.record_outcome,
                "expected_customer_seq": max(
                    m["seq"] for m in c["messages"] if m["author_role"] == "customer"
                ),
            },
        )
        staff.request(
            "/staff/economics/samples",
            {"conversation_id": c["id"], "label": "phase6-synthetic-quote-and-kb"},
        )
        report = staff.request("/staff/economics")
        (DEST / "economics-measured.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2)
        )
        print(json.dumps(report["forecast"], ensure_ascii=False, indent=2))
        return
    if not args.authorize_live:
        parser.error(
            "Paid measurement requires explicit --authorize-live and current user authorization"
        )
    if (DEST / "pilot-conversation.json").exists():
        parser.error("Pilot already exists. No automatic repeat or spending reset.")
    # Each continuation is counted. Cap six HTTP requests; eight RUB are a safety
    # reservation, not a target spend. Only this new local project is reachable.
    with (DEST / "pilot-permit.log").open("w") as log:
        subprocess.run(
            [
                "python3",
                str(ROOT / "scripts/agent.py"),
                "live",
                "--authorize-live",
                "--budget-rub",
                "8",
                "--max-requests",
                "6",
            ],
            cwd=ROOT,
            stdout=log,
            check=True,
        )
    report = {"synthetic": True, "prompts": PROMPTS, "turn_seconds": []}
    try:
        import http.cookiejar
        import urllib.request

        client = Browser()
        jar = http.cookiejar.MozillaCookieJar(
            str(ROOT / ".runtime/phase6-customer.cookies")
        )
        client.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar)
        )
        session = client.request("/client/session")
        client.csrf = session["csrf"]
        jar.save(ignore_discard=True, ignore_expires=True)
        (ROOT / ".runtime/phase6-customer.cookies").chmod(0o600)
        cid = session["conversation"]["id"]
        for prompt in PROMPTS:
            start = time.monotonic()
            client.request(
                f"/client/conversations/{cid}/messages",
                {"text": prompt, "external_id": str(uuid4())},
            )
            while time.monotonic() - start < 140:
                c = client.request(f"/client/conversations/{cid}")
                if not c["agent_busy"]:
                    break
                time.sleep(0.5)
            report["conversation"] = c
            report["turn_seconds"].append(round(time.monotonic() - start, 3))
            if c["agent_busy"] or c["status"] != "bot_active":
                raise RuntimeError(
                    "Pilot did not complete normally; no automatic retry"
                )
        report["trace"] = staff.request(f"/staff/conversations/{cid}/trace")
    finally:
        (DEST / "pilot-conversation.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2)
        )
        with (DEST / "pilot-off.log").open("w") as log:
            subprocess.run(
                ["python3", str(ROOT / "scripts/agent.py"), "off"],
                cwd=ROOT,
                stdout=log,
                check=True,
            )
    print(
        json.dumps(
            {
                "conversation_id": cid,
                "turn_seconds": report["turn_seconds"],
                "review": str(DEST / "pilot-conversation.json"),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
