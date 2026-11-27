"""Initialize fresh server-only secrets; never import local sessions or permits."""

import base64
import hashlib
import json
import os
import secrets
import subprocess
from pathlib import Path

from agent_config import build_config

ROOT = Path(__file__).resolve().parents[1]
SHARED = Path("/srv/ai-support/shared")


def private_file(path, body, *, group=None):
    path.write_bytes(body if isinstance(body, bytes) else body.encode())
    if group is not None:
        os.chown(path, 0, group)
    path.chmod(0o440 if group is not None else 0o600)


def main():
    if os.geteuid() != 0 or not Path("/etc/ai-support-server").is_file():
        raise SystemExit("Run only on the explicitly bootstrapped new server as root")
    os.umask(0o077)
    SHARED.mkdir(mode=0o700, parents=True, exist_ok=True)
    (SHARED / "agent").mkdir(mode=0o700, exist_ok=True)
    (SHARED / "imports").mkdir(mode=0o755, exist_ok=True)
    (SHARED / "imports").chmod(0o755)
    env = SHARED / "server.env"
    if not env.exists():
        names = [
            "POSTGRES_PASSWORD",
            "APP_DB_PASSWORD",
            "APP_CSRF_SECRET",
            "OPENCLAW_GATEWAY_TOKEN",
            "SUPPORT_INTERNAL_TOKEN",
            "SUPPORT_PROVIDER_TOKEN",
        ]
        private_file(
            env,
            "\n".join(k + "=" + secrets.token_hex(32) for k in names)
            + "\nSHARED_ROOT="
            + str(SHARED)
            + "\n",
        )
    accounts = SHARED / "accounts.json"
    if not accounts.exists():
        users = [
            {
                "email": "admin@itc-hub.ru",
                "display_name": "Администратор",
                "role": "admin",
            },
            {
                "email": "manager@itc-hub.ru",
                "display_name": "Менеджер",
                "role": "manager",
            },
        ]
        for user in users:
            user["password"] = secrets.token_urlsafe(24)
        private_file(
            accounts, json.dumps(users, ensure_ascii=False, indent=2), group=20001
        )
    device = SHARED / "agent/device.json"
    if not device.exists():
        private = subprocess.check_output(
            ["openssl", "genpkey", "-algorithm", "ED25519"]
        )
        public = subprocess.check_output(
            ["openssl", "pkey", "-pubout", "-outform", "DER"], input=private
        )[-32:]
        private_file(
            device,
            json.dumps(
                {
                    "id": hashlib.sha256(public).hexdigest(),
                    "publicKey": base64.urlsafe_b64encode(public).decode().rstrip("="),
                    "privateKey": private.decode(),
                }
            ),
            group=20001,
        )
    key = SHARED / "agent/polza.key"
    if not key.exists():
        private_file(key, "", group=20001)
    private_file(
        SHARED / "agent/openclaw.json",
        json.dumps(build_config(ROOT), ensure_ascii=False, indent=2),
    )
    print(
        "Server identities/config ready; existing credentials preserved; no spending authorized."
    )


if __name__ == "__main__":
    main()
