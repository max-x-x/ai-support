"""Generate only this project's local app credentials. Never reads the model .env."""

import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
runtime = ROOT / ".runtime"
runtime.mkdir(exist_ok=True, mode=0o700)
(runtime / "imports").mkdir(exist_ok=True, mode=0o755)
os.umask(0o077)
env = runtime / "app.env"
if not env.exists():
    env.write_text(
        "\n".join(
            [
                "POSTGRES_PASSWORD=" + secrets.token_hex(24),
                "APP_DB_PASSWORD=" + secrets.token_hex(24),
                "APP_CSRF_SECRET=" + secrets.token_hex(32),
                "APP_PORT=21880",
                "",
            ]
        )
    )
else:
    # Phase 3 admission uses PostgreSQL permits, not the obsolete Phase 1 flag.
    env.write_text(
        "\n".join(
            line
            for line in env.read_text().splitlines()
            if not line.startswith("AGENT_ENABLED=")
        )
        + "\n"
    )
accounts = runtime / "accounts.json"
if not accounts.exists():
    users = [
        {
            "email": "admin@softline.test",
            "display_name": "Администратор",
            "role": "admin",
        },
        {
            "email": "manager@softline.test",
            "display_name": "Анна · поддержка",
            "role": "manager",
        },
        {
            "email": "manager2@softline.test",
            "display_name": "Михаил · поддержка",
            "role": "manager",
        },
    ]
    for user in users:
        user["password"] = secrets.token_urlsafe(18)
    accounts.write_text(json.dumps(users, ensure_ascii=False, indent=2))
    (runtime / "logins.md").write_text(
        "# Локальный кабинет Softline\n\nhttp://127.0.0.1:21880/admin\n\n"
        + "\n".join(
            f"- {u['display_name']}: `{u['email']}` / `{u['password']}`" for u in users
        )
        + "\n\nТолько для этого локального стенда. Не публиковать.\n"
    )
for path in (env, accounts, runtime / "logins.md"):
    if path.exists():
        path.chmod(0o600)
print(
    "Local settings ready: .runtime/app.env; logins: .runtime/logins.md (existing credentials preserved)"
)
