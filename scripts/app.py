"""Local-only lifecycle for ai-support-app. Does not read the LLM .env."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("up", "down", "status", "test", "browser-test", "restart", "logs"),
    )
    parser.add_argument(
        "--docker-socket", type=Path, default=Path.home() / ".orbstack/run/docker.sock"
    )
    args = parser.parse_args()
    socket = args.docker_socket.expanduser().resolve()
    if not socket.is_socket():
        parser.error(
            "An existing local Unix Docker socket is required; remote contexts are not used"
        )
    if args.action == "up":
        subprocess.run(
            [sys.executable, str(ROOT / "scripts/prepare_app.py")], check=True
        )
        subprocess.run(
            [sys.executable, str(ROOT / "scripts/prepare_agent.py")], check=True
        )
    env_file = ROOT / ".runtime/app.env"
    if not env_file.exists():
        parser.error("Run python3 scripts/app.py up first")
    # Shell settings cannot override project credentials or select other Compose files.
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "DOCKER_"))
    }
    allowed = {
        "POSTGRES_PASSWORD",
        "APP_DB_PASSWORD",
        "APP_CSRF_SECRET",
        "APP_PORT",
        "AGENT_ENABLED",
        "OPENCLAW_GATEWAY_TOKEN",
        "SUPPORT_INTERNAL_TOKEN",
        "SUPPORT_PROVIDER_TOKEN",
    }
    agent_env = ROOT / ".runtime/agent.env"
    for line in (env_file.read_text() + "\n" + agent_env.read_text()).splitlines():
        if not line or line.startswith("#"):
            continue
        key, value = line.split("=", 1)
        if key not in allowed:
            parser.error("Unexpected setting in .runtime/app.env")
        env[key] = value
    command = [
        "docker",
        "--host",
        "unix://" + str(socket),
        "compose",
        "--project-name",
        "ai-support-app",
        "--env-file",
        str(env_file),
        "--env-file",
        str(agent_env),
        "-f",
        str(ROOT / "compose.app.yaml"),
    ]
    options = {
        "up": ["up", "-d", "--build", "--wait", "--wait-timeout", "150"],
        "down": ["down"],  # Deliberately no volume removal.
        "status": ["ps", "-a"],
        "restart": ["restart", "db", "api", "worker"],
        "test": ["--profile", "test", "run", "--build", "--rm", "tests"],
        "logs": ["logs", "--tail", "80", "api", "worker", "web"],
    }
    if args.action == "browser-test":
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(ROOT / ".runtime/browsers")
        env["APP_DOCKER_SOCKET"] = str(socket)
        subprocess.run(
            [str(ROOT / "frontend/node_modules/.bin/playwright"), "test"],
            cwd=ROOT / "frontend",
            env=env,
            check=True,
        )
    else:
        subprocess.run(command + options[args.action], cwd=ROOT, env=env, check=True)


if __name__ == "__main__":
    main()
