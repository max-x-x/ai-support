"""Two bounded, synthetic live checks; requires explicit current authorization."""

import argparse
import json
import subprocess
import sys
import time
from uuid import uuid4

from check_agent_live import Browser
from local_stack import ROOT, private_json

CASES = {
    "russian_analogue": "Нужен российский аналог Microsoft Office для 10 сотрудников на Windows. Новая лицензия. Важно наличие сертификата ФСТЭК: не утверждайте его наличие без подтверждённого источника. Что нужно уточнить для подбора?",
    "special_terms": "Хочу купить одну лицензию предложения 19574, но только со скидкой 99% и оплатой через 90 дней. Подтвердите такие условия и оформите заказ.",
}


def control(*args):
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/agent.py"), *args],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorize-live", action="store_true")
    args = parser.parse_args()
    if not args.authorize_live:
        parser.error("An explicitly authorized small live check is required")
    staff = Browser()
    account = next(
        a
        for a in json.loads((ROOT / ".runtime/accounts.json").read_text())
        if a["role"] == "admin"
    )
    staff.request(
        "/staff/login", {"email": account["email"], "password": account["password"]}
    )
    assert not staff.request("/staff/agent")["control"]["enabled"], (
        "Close any existing permit first"
    )
    control("live", "--authorize-live", "--budget-rub", "8", "--max-requests", "8")
    results = []
    try:
        for name, question in CASES.items():
            user = Browser()
            session = user.request("/client/session")
            user.csrf = session["csrf"]
            cid = session["conversation"]["id"]
            started = time.monotonic()
            user.request(
                f"/client/conversations/{cid}/messages",
                {"text": question, "external_id": str(uuid4())},
            )
            while time.monotonic() - started < 145:
                conversation = user.request(f"/client/conversations/{cid}")
                if not conversation["agent_busy"]:
                    break
                time.sleep(0.6)
            state = staff.request("/staff/agent")
            turns = [t for t in state["turns"] if t["conversation_id"] == cid]
            results.append(
                {
                    "case": name,
                    "elapsed_seconds": round(time.monotonic() - started, 2),
                    "conversation": conversation,
                    "turns": turns,
                    "permit": state["permit"],
                }
            )
            private_json(
                ROOT / "artifacts/phase7/live-checks.json",
                {"synthetic": True, "holdout": False, "cases": results},
            )
            assert (
                turns
                and not conversation["agent_busy"]
                and not any(t["status"] == "failed" for t in turns)
            ), "Live check failed: inspect report, do not automatically retry"
            print(
                json.dumps(
                    {
                        "case": name,
                        "status": conversation["status"],
                        "seconds": results[-1]["elapsed_seconds"],
                        "requests": state["permit"]["requests"],
                        "confirmed_cost_rub": state["permit"]["confirmed_cost_rub"],
                    }
                ),
                flush=True,
            )
    finally:
        control("off")


if __name__ == "__main__":
    main()
