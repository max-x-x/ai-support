#!/usr/bin/env python3
"""Operate only the bounded local live probe. Paid tests require an explicit flag."""

import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "ai-support-phase0-live"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=["status", "test", "after-restart", "collect", "disarm", "down"],
    )
    parser.add_argument("--authorize-live", action="store_true")
    parser.add_argument(
        "--docker-socket", type=Path, default=Path.home() / ".orbstack/run/docker.sock"
    )
    args = parser.parse_args()
    if args.action in ("test", "after-restart") and not args.authorize_live:
        raise SystemExit(
            "Paid tests require --authorize-live and an unexpired prepared permit."
        )
    socket = args.docker_socket.resolve(strict=True)
    if not stat.S_ISSOCK(socket.stat().st_mode):
        raise SystemExit("Only a local Unix Docker socket is permitted.")
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("DOCKER_", "COMPOSE_"))
    }
    compose = [
        "docker",
        "--host",
        f"unix://{socket}",
        "compose",
        "--project-directory",
        str(ROOT),
        "--project-name",
        PROJECT,
        "--env-file",
        str(ROOT / ".runtime/live/compose.env"),
        "-f",
        str(ROOT / "compose.phase0-live.yaml"),
    ]

    def run(args, capture=False):
        result = subprocess.run(
            compose + args,
            cwd=ROOT,
            env=env,
            check=True,
            text=True,
            stdout=subprocess.PIPE if capture else None,
        )
        return result.stdout if capture else None

    def disarm():
        run(
            [
                "exec",
                "-T",
                "gateway",
                "node",
                "-e",
                "fetch('http://polza-bridge:8080/disarm',{method:'POST',headers:{Authorization:'Bearer '+process.env.OPENCLAW_GATEWAY_TOKEN}}).then(r=>{if(!r.ok)process.exit(1);console.log('Live permit closed; no further paid requests allowed.');}).catch(()=>process.exit(1))",
            ]
        )

    def collect():
        target = ROOT / "artifacts/phase0-live"
        target.mkdir(parents=True, exist_ok=True)
        for service, source, name in [
            ("gateway", "/home/node/.openclaw/phase0-live-checks.json", "checks.json"),
            ("polza-bridge", "/ledger/ledger.json", "ledger.json"),
        ]:
            data = run(
                [
                    "exec",
                    "-T",
                    service,
                    "node",
                    "-e",
                    "process.stdout.write(require('node:fs').readFileSync("
                    + json.dumps(source)
                    + ",'utf8'))",
                ],
                True,
            )
            parsed = json.loads(data)
            (target / name).write_text(
                json.dumps(parsed, ensure_ascii=False, indent=2) + "\n"
            )
        print("Saved live checks and provider usage ledger (no credentials).")

    if args.action == "status":
        run(["ps", "--all"])
    elif args.action == "test":
        run(["exec", "-T", "gateway", "node", "/probe/live-runtime.mjs"])
    elif args.action == "after-restart":
        run(["restart", "gateway"])
        run(["up", "-d", "--no-deps", "--wait", "--wait-timeout", "120", "gateway"])
        run(
            [
                "exec",
                "-T",
                "gateway",
                "node",
                "/probe/live-runtime.mjs",
                "--after-restart",
            ]
        )
    elif args.action == "collect":
        collect()
    elif args.action == "disarm":
        disarm()
    elif args.action == "down":
        # Stop even if the gateway is already unhealthy; never remove state volumes.
        try:
            disarm()
        finally:
            run(["down"])


if __name__ == "__main__":
    try:
        main()
    except (subprocess.CalledProcessError, OSError) as error:
        print(
            "Live probe operation failed; inspect only this project. No budget reset performed.",
            file=sys.stderr,
        )
        raise SystemExit(1) from error
