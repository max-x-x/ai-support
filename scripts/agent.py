"""Control this local agent only. Live authorizations never reuse the Phase 0 ledger."""

import argparse
import os
import subprocess
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("action", choices=("fixture", "live", "off", "status"))
parser.add_argument("--authorize-live", action="store_true")
parser.add_argument("--budget-rub", default="20")
parser.add_argument("--max-requests", type=int)
args = parser.parse_args()
socket = Path.home() / ".orbstack/run/docker.sock"
if not socket.resolve().is_socket():
    parser.error("Existing local OrbStack Unix socket required")
if args.action == "live":
    if not args.authorize_live:
        parser.error(
            "Live calls require explicit --authorize-live and current user authorization"
        )
    values = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    budget = Decimal(args.budget_rub)
    if (
        values.get("LLM_PROVIDER") != "polza"
        or values.get("LLM_MODEL") != "openai/gpt-6-luna-pro"
        or values.get("POLZA_BASE_URL") != "https://polza.ai/api/v1"
        or not values.get("POLZA_API_KEY")
        or not budget.is_finite()
        or not 0 < budget <= min(Decimal(20), Decimal(values["LIVE_TEST_BUDGET_RUB"]))
    ):
        parser.error(
            "Provider/model/key or budget do not match the authorized local configuration"
        )
    # Preserve the mounted inode. The key is neither printed nor passed in arguments.
    key = ROOT / ".runtime/agent/polza.key"
    key.write_text(values["POLZA_API_KEY"])
    key.chmod(0o600)
env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "DOCKER_"))}
command = [
    "docker",
    "--host",
    "unix://" + str(socket.resolve()),
    "compose",
    "--project-name",
    "ai-support-app",
    "--env-file",
    str(ROOT / ".runtime/app.env"),
    "--env-file",
    str(ROOT / ".runtime/agent.env"),
    "-f",
    str(ROOT / "compose.app.yaml"),
]
for filename in ("app.env", "agent.env"):
    for line in (ROOT / ".runtime" / filename).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k] = v
if args.action == "status":
    command += ["exec", "-T", "api", "python", "-m", "app.agent_admin", "status"]
else:
    command += [
        "run",
        "--rm",
        "--no-deps",
        "migrate",
        "python",
        "-m",
        "app.agent_admin",
        args.action,
        "--budget-rub",
        args.budget_rub,
    ]
    if args.max_requests is not None:
        command += ["--max-requests", str(args.max_requests)]
subprocess.run(command, cwd=ROOT, env=env, check=True)
