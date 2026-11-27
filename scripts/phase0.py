#!/usr/bin/env python3
"""Manage only this project's offline Compose stack through a local Unix socket."""

import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "ai-support-phase0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["up", "status", "verify", "test", "down"])
    parser.add_argument(
        "--docker-socket", type=Path, default=Path.home() / ".orbstack/run/docker.sock"
    )
    args = parser.parse_args()
    sock = args.docker_socket.resolve(strict=True)
    if not stat.S_ISSOCK(sock.stat().st_mode):
        raise SystemExit(
            "A local Unix Docker socket is required; remote endpoints are not supported."
        )
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("DOCKER_", "COMPOSE_"))
    }
    docker = ["docker", "--host", f"unix://{sock}"]
    compose = docker + [
        "compose",
        "--project-directory",
        str(ROOT),
        "--project-name",
        PROJECT,
        "--env-file",
        str(ROOT / ".runtime/phase0.env"),
        "-f",
        str(ROOT / "compose.phase0.yaml"),
    ]

    def run(command, capture=False):
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=env,
            check=True,
            text=True,
            stdout=subprocess.PIPE if capture else None,
        )
        return result.stdout if capture else None

    def verify():
        ids = run(compose + ["ps", "--all", "--quiet"], True).split()
        if not ids:
            raise SystemExit("Start the project with up first.")
        containers = json.loads(run(docker + ["inspect", *ids], True))
        summary = []
        for c in containers:
            assert c["Config"]["Labels"]["com.docker.compose.project"] == PROJECT
            assert not c["HostConfig"]["PortBindings"], (
                "Host ports must remain unpublished in phase 0"
            )
            assert c["HostConfig"]["ReadonlyRootfs"]
            assert c["HostConfig"]["Privileged"] is False
            for mount in c["Mounts"]:
                if mount["Type"] == "bind":
                    assert Path(mount["Source"]).is_relative_to(ROOT), (
                        "Unexpected host mount"
                    )
                    assert mount["RW"] is False, "Code/config mounts must be read-only"
                elif mount["Type"] == "volume":
                    assert mount["Name"] == PROJECT + "_state"
            assert set(c["NetworkSettings"]["Networks"]) == {PROJECT + "_probe"}
            summary.append(
                {
                    "service": c["Config"]["Labels"]["com.docker.compose.service"],
                    "status": c["State"]["Status"],
                    "user": c["Config"]["User"],
                    "memory_limit_bytes": c["HostConfig"]["Memory"],
                    "image_id": c["Image"],
                }
            )
        network = json.loads(
            run(docker + ["network", "inspect", PROJECT + "_probe"], True)
        )[0]
        assert network["Internal"] is True
        output = {
            "project": PROJECT,
            "network_internal": True,
            "host_ports": [],
            "code_and_config_read_only": True,
            "containers": summary,
        }
        target = ROOT / "artifacts/phase0"
        target.mkdir(parents=True, exist_ok=True)
        (target / "isolation.json").write_text(json.dumps(output, indent=2) + "\n")
        print(
            "PASS project isolation: internal network, no host ports, project-only mounts, read-only rootfs"
        )

    if args.action == "up":
        run([sys.executable, str(ROOT / "scripts/prepare_phase0.py")])
        run(compose + ["up", "-d", "--wait", "--wait-timeout", "120"])
        verify()
    elif args.action == "status":
        run(compose + ["ps", "--all"])
    elif args.action == "verify":
        verify()
    elif args.action == "down":
        # No --volumes, prune, or other-project operations.
        run(compose + ["down"])
    elif args.action == "test":
        verify()
        run(compose + ["exec", "-T", "gateway", "node", "/probe/runtime.mjs"])
        run(compose + ["restart", "gateway"])
        run(
            compose
            + ["up", "-d", "--no-deps", "--wait", "--wait-timeout", "120", "gateway"]
        )
        run(
            compose
            + ["exec", "-T", "gateway", "node", "/probe/runtime.mjs", "--after-restart"]
        )
        report = run(
            compose
            + [
                "exec",
                "-T",
                "gateway",
                "node",
                "-e",
                "process.stdout.write(require('node:fs').readFileSync('/home/node/.openclaw/phase0-results.json','utf8'))",
            ],
            True,
        )
        data = json.loads(report)
        assert all(c["status"] == "passed" for c in data["checks"])
        target = ROOT / "artifacts/phase0"
        target.mkdir(parents=True, exist_ok=True)
        (target / "checks.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        )
        print(
            f"PASS {len(data['checks'])} offline checks; these checks do not call a real model."
        )


if __name__ == "__main__":
    try:
        main()
    except (subprocess.CalledProcessError, AssertionError, OSError) as error:
        raise SystemExit(f"Phase 0 operation failed: {error}") from error
