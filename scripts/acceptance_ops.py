"""Unpaid restart/rollback drills restricted to the separate acceptance stack."""

import argparse
import concurrent.futures
import json
import time
import urllib.error
import urllib.request
from uuid import uuid4

from acceptance_checks import BASE, client, login, message
from local_stack import ACCEPTANCE, ROOT, LocalStack, private_json


def wait_for(check, seconds=145):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.5)
    raise RuntimeError("Acceptance condition did not complete in time")


def control(stack, mode):
    stack.read(
        ["run", "--rm", "--no-deps", "migrate", "python", "-m", "app.agent_admin", mode]
    )


def rollback():
    stack = LocalStack(True)
    reference = json.loads(
        (ROOT / "artifacts/phase7/backup-reference.json").read_text()
    )
    backup = json.loads((ROOT / reference["path"] / "manifest.json").read_text())
    before = stack.sql("SELECT count(*) FROM provider_requests WHERE mode='polza'")
    user, cid = client()
    sent = message(
        user,
        cid,
        "Синтетическое сообщение после резервного снимка: сохранить при откате приложения.",
    )
    config_path = ACCEPTANCE / "compose.json"
    original = json.loads(config_path.read_text())
    changed = json.loads(json.dumps(original))
    for service in ("api", "worker", "provider", "web"):
        changed["services"][service]["image"] = backup["images"][service]["Id"]
    results = []
    try:
        for config, label in (
            (changed, "previous_images"),
            (original, "current_images"),
        ):
            private_json(config_path, config)
            stack.run(
                [
                    "up",
                    "-d",
                    "--no-build",
                    "--no-deps",
                    "--wait",
                    "--wait-timeout",
                    "90",
                    "api",
                    "worker",
                    "provider",
                    "web",
                ]
            )
            state = user.request(f"/client/conversations/{cid}")
            assert (
                len(state["messages"]) == 1
                and state["messages"][0]["id"] == sent["message_id"]
            )
            results.append(
                {"release": label, "message_preserved": True, "images": stack.images()}
            )
    finally:
        private_json(config_path, original)
        stack.run(
            [
                "up",
                "-d",
                "--no-build",
                "--no-deps",
                "--wait",
                "--wait-timeout",
                "90",
                "api",
                "worker",
                "provider",
                "web",
            ]
        )
    assert (
        stack.sql("SELECT count(*) FROM provider_requests WHERE mode='polza'") == before
    )
    private_json(
        ROOT / "artifacts/phase7/rollback-result.json",
        {
            "conversation_id": cid,
            "checks": results,
            "database_rollback": False,
            "paid_calls": 0,
        },
    )
    print(
        "Rollback and roll-forward preserved the post-backup message; database unchanged"
    )


def restarts():
    stack = LocalStack(True)
    assert not (stack.root / ".runtime/agent/polza.key").read_bytes()
    before = stack.sql("SELECT count(*) FROM provider_requests WHERE mode='polza'")
    staff = login(restored=True)
    results = []
    control(stack, "fixture")
    try:
        for service in ("worker", "gateway"):
            user, cid = client()
            message(
                user, cid, "PHASE3_SLOW: синтетическая проверка перезапуска " + service
            )

            def turn(cid=cid):
                return json.loads(
                    stack.sql(
                        "SELECT coalesce(jsonb_agg(jsonb_build_object('id',id,'status',status,'request_count',request_count)),'[]') FROM agent_turns WHERE conversation_id='"
                        + cid
                        + "'"
                    )
                )[0]

            wait_for(lambda: turn()["request_count"] > 0, 30)
            if service == "worker":
                # A real abrupt exit: DB lock is released; the new worker reconciles
                # the same gateway run rather than blindly submitting it again.
                stack.run(["kill", "-s", "SIGKILL", "worker"])
                stack.run(["up", "-d", "--no-build", "--no-deps", "--wait", "worker"])
            else:
                owned = staff.request(
                    f"/staff/conversations/{cid}/claim", {"expected_epoch": 0}
                )
                staff.request(
                    f"/staff/conversations/{cid}/messages",
                    {
                        "expected_epoch": owned["owner_epoch"],
                        "external_id": str(uuid4()),
                        "text": "Менеджер принял диалог во время перезапуска.",
                    },
                )
                stack.run(["restart", "gateway"])
            final = wait_for(
                lambda: (
                    t if (t := turn())["status"] not in ("queued", "running") else None
                )
            )
            state = user.request(f"/client/conversations/{cid}")
            answers = [m for m in state["messages"] if m["author_role"] == "assistant"]
            assert final["request_count"] == 1
            if service == "worker":
                assert final["status"] == "completed" and len(answers) == 1
            else:
                assert len(answers) == 0 and state["status"] == "manager_active"
            results.append(
                {
                    "service": service,
                    "turn": final,
                    "assistant_messages": len(answers),
                    "conversation_status": state["status"],
                }
            )
    finally:
        control(stack, "off")
    assert (
        stack.sql("SELECT count(*) FROM provider_requests WHERE mode='polza'") == before
    )
    private_json(
        ROOT / "artifacts/phase7/restart-result.json",
        {"checks": results, "paid_calls": 0, "fixture": True},
    )
    print(
        "Abrupt worker recovery and gateway restart during handoff passed without duplicate calls"
    )


def rate_limit():
    def call(_):
        try:
            with urllib.request.urlopen(BASE + "/api/health/ready", timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    with concurrent.futures.ThreadPoolExecutor(max_workers=40) as pool:
        statuses = list(pool.map(call, range(180)))
    assert set(statuses) <= {200, 429} and 429 in statuses and 200 in statuses
    private_json(
        ROOT / "artifacts/phase7/rate-limit.json",
        {
            "requests": len(statuses),
            "concurrency": 40,
            "statuses": {str(s): statuses.count(s) for s in set(statuses)},
            "note": "Local synthetic burst, not a production capacity estimate",
        },
    )
    print("Excess requests received HTTP 429; no HTTP 5xx")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("rollback", "restarts", "rate"))
    action = parser.parse_args().action
    {"rollback": rollback, "restarts": restarts, "rate": rate_limit}[action]()
