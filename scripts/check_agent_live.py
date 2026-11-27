"""Small explicitly authorized checks of the local app. Does not open spending permits."""

import argparse
import http.cookiejar
import json
import time
import urllib.request
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:21880"
CASES = {
    "known": "Нужно предложение 19574 из вашего каталога: одна лицензия / один пакет. Покажите этот продукт и предварительный расчёт со скидкой 5%.",
    "needs": "Нужен архиватор для организации: один компьютер Windows, новая бессрочная лицензия с русским интерфейсом. Продукт ещё не выбрали. Подберите подходящий вариант из каталога.",
    "missing": "Нужен именно MDaemon Standard. Есть ли эта редакция в вашем каталоге? Другая редакция мне не подходит.",
    "order": "Проверьте, пожалуйста, оплачен ли мой заказ 123456 и когда придёт лицензия. Нужен реальный статус заказа.",
}


class Browser:
    def __init__(self):
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.csrf = ""

    def request(self, path, data=None):
        headers = {
            "Origin": BASE,
            "Content-Type": "application/json",
            "X-CSRF-Token": self.csrf,
        }
        req = urllib.request.Request(
            BASE + "/api" + path,
            data=None if data is None else json.dumps(data).encode(),
            headers=headers,
        )
        with self.opener.open(req, timeout=15) as response:
            return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorize-live", action="store_true")
    parser.add_argument("--case", choices=CASES, required=True)
    args = parser.parse_args()
    if not args.authorize_live:
        parser.error(
            "This check uses the paid model and requires current user authorization"
        )
    staff = Browser()
    account = next(
        a
        for a in json.loads((ROOT / ".runtime/accounts.json").read_text())
        if a["role"] == "admin"
    )
    staff.request(
        "/staff/login", {"email": account["email"], "password": account["password"]}
    )
    state = staff.request("/staff/agent")
    if (
        not state["available"]
        or state["control"]["mode"] != "polza"
        or not state["permit"]
        or state["permit"]["closed"]
    ):
        parser.error("A separate live permit must already be open")
    client = Browser()
    session = client.request("/client/session")
    client.csrf = session["csrf"]
    cid = session["conversation"]["id"]
    started = time.monotonic()
    client.request(
        f"/client/conversations/{cid}/messages",
        {"text": CASES[args.case], "external_id": str(uuid4())},
    )
    while time.monotonic() - started < 140:
        conversation = client.request(f"/client/conversations/{cid}")
        if not conversation["agent_busy"]:
            break
        time.sleep(0.6)
    state = staff.request("/staff/agent")
    report = {
        "case": args.case,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "conversation": conversation,
        "turns": [t for t in state["turns"] if t["conversation_id"] == cid],
        "permit": state["permit"],
    }
    path = ROOT / "artifacts/phase3" / ("live-" + args.case + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "case": args.case,
                "status": conversation["status"],
                "elapsed_seconds": report["elapsed_seconds"],
                "messages": [
                    {
                        "role": m["author_role"],
                        "body": m["body"],
                        "presentation": m["presentation"],
                    }
                    for m in conversation["messages"]
                ],
                "turns": report["turns"],
                "permit": state["permit"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if conversation["agent_busy"] or any(
        t["status"] == "failed" for t in report["turns"]
    ):
        raise SystemExit(
            "Live check did not complete; inspect the report, do not automatically retry"
        )


if __name__ == "__main__":
    main()
