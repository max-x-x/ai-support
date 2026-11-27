"""Small, unpaid functional/load checks against the isolated local stand only."""

import concurrent.futures
import http.cookiejar
import json
import time
import urllib.error
import urllib.request
from statistics import median
from uuid import uuid4

from local_stack import ACCEPTANCE, ROOT, LocalStack, fingerprint, private_json

BASE = "http://127.0.0.1:21980"


class Browser:
    def __init__(self):
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.csrf = ""

    def request(self, path, data=None, expected=200):
        req = urllib.request.Request(
            BASE + "/api" + path,
            data=None if data is None else json.dumps(data).encode(),
            headers={
                "Origin": BASE,
                "Content-Type": "application/json",
                "X-CSRF-Token": self.csrf,
            },
        )
        try:
            response = self.opener.open(req, timeout=20)
        except urllib.error.HTTPError as exc:
            if exc.code != expected:
                raise
            response = exc
        with response:
            assert response.status == expected, (path, response.status)
            return json.load(response)


def login(restored=False):
    path = (ROOT if restored else ACCEPTANCE / "src") / ".runtime/accounts.json"
    account = next(a for a in json.loads(path.read_text()) if a["role"] == "admin")
    staff = Browser()
    s = staff.request(
        "/staff/login", {"email": account["email"], "password": account["password"]}
    )
    staff.csrf = s["csrf"]
    return staff


def client():
    c = Browser()
    s = c.request("/client/session")
    c.csrf = s["csrf"]
    return c, s["conversation"]["id"]


def message(c, cid, text, external_id=None):
    return c.request(
        f"/client/conversations/{cid}/messages",
        {"text": text, "external_id": external_id or str(uuid4())},
    )


def main():
    stack = LocalStack(True)
    before = fingerprint(stack)
    assert before["messages"]["count"] == 0, (
        "Clean-start check must run before restore, only once"
    )
    assert stack.sql("SELECT count(*) FROM provider_requests") == "0"
    staff = login()
    c, cid = client()
    mid = str(uuid4())
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        replies = list(
            executor.map(
                lambda _: message(c, cid, "Синтетическая проверка нового стенда", mid),
                range(6),
            )
        )
    assert len({r["message_id"] for r in replies}) == 1
    assert sum(not r["duplicate"] for r in replies) == 1
    owned = staff.request(f"/staff/conversations/{cid}/claim", {"expected_epoch": 0})
    staff.request(
        f"/staff/conversations/{cid}/messages",
        {
            "expected_epoch": owned["owner_epoch"],
            "external_id": str(uuid4()),
            "text": "Ответ менеджера в чистом локальном окружении.",
        },
    )
    stranger, _ = client()
    stranger.request(f"/client/conversations/{cid}", expected=404)
    assert len(c.request(f"/client/conversations/{cid}")["messages"]) == 2
    delays = []

    def scenario(i):
        user, uid = client()
        start = time.monotonic()
        key = str(uuid4())
        a = message(user, uid, "Параллельный синтетический клиент " + str(i), key)
        b = message(user, uid, "Параллельный синтетический клиент " + str(i), key)
        assert a["message_id"] == b["message_id"] and b["duplicate"]
        assert len(user.request(f"/client/conversations/{uid}")["messages"]) == 1
        return time.monotonic() - start

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        delays = list(executor.map(scenario, range(12)))
    stack.run(["restart", "db", "api", "worker"])
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            c.request("/health/ready")
            break
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
            time.sleep(0.5)
    assert len(c.request(f"/client/conversations/{cid}")["messages"]) == 2
    after = fingerprint(stack)
    assert after["messages"]["count"] == 14
    assert stack.sql("SELECT count(*) FROM provider_requests") == "0"
    private_json(
        ROOT / "artifacts/phase7/clean-checks.json",
        {
            "manual_chat": True,
            "duplicate_race": True,
            "foreign_session_denied": True,
            "restart_preserves_history": True,
            "isolated_clients": 12,
            "concurrency": 4,
            "logical_messages": 14,
            "provider_calls": 0,
            "scenario_seconds_p50": round(median(delays), 4),
            "scenario_seconds_max": round(max(delays), 4),
            "note": "Session + message + duplicate + history; synthetic, local Mac, not LLM throughput or production SLA",
            "before": before,
            "after": after,
        },
    )
    print(
        "Clean start, manual chat, idempotency, restart and 12 isolated client scenarios passed; zero model calls"
    )


if __name__ == "__main__":
    main()
