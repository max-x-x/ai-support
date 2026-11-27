"""Versioned SQL migrations and local account bootstrap; only project credentials."""

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
from argon2 import PasswordHasher
from psycopg import sql


def migrate():
    dsn = os.environ["MIGRATION_DATABASE_URL"]
    with psycopg.connect(dsn) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(719001)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations(version text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        for path in sorted(Path("/app/migrations").glob("*.sql")):
            text = path.read_text()
            digest = hashlib.sha256(text.encode()).hexdigest()
            previous = conn.execute(
                "SELECT sha256 FROM schema_migrations WHERE version=%s", (path.name,)
            ).fetchone()
            if previous:
                if previous[0] != digest:
                    raise RuntimeError("Applied migration checksum changed; add a new migration")
                continue
            conn.execute(text, prepare=False)
            conn.execute(
                "INSERT INTO schema_migrations(version,sha256) VALUES(%s,%s)", (path.name, digest)
            )
            print("Applied", path.name, flush=True)
        role = "support_app"
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
            conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(os.environ["APP_DB_PASSWORD"])
                )
            )
        conn.execute("GRANT USAGE ON SCHEMA public TO support_app")
        conn.execute(
            "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO support_app"
        )
        conn.execute("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO support_app")
        conn.execute("REVOKE UPDATE,DELETE ON messages,stream_events,audit_events FROM support_app")
        conn.execute(
            "REVOKE UPDATE,DELETE ON catalog_offers,catalog_categories,knowledge_documents,knowledge_chunks FROM support_app"
        )
        conn.execute(
            "REVOKE UPDATE,DELETE ON agent_evidence,agent_tool_calls,sales_quotes FROM support_app"
        )
        conn.execute("REVOKE INSERT,DELETE ON agent_permits FROM support_app")
        conn.execute("REVOKE UPDATE,DELETE ON agent_profiles,widget_site_versions FROM support_app")
        conn.execute(
            "REVOKE UPDATE,DELETE ON sales_documents,document_confirmations,knowledge_reviews FROM support_app"
        )
        conn.execute(
            "REVOKE UPDATE,DELETE ON conversation_outcomes,measurement_samples FROM support_app"
        )
        conn.execute(
            "REVOKE INSERT,UPDATE,DELETE ON schema_migrations,staff_users FROM support_app"
        )
        path = Path(os.environ.get("BOOTSTRAP_ACCOUNTS_FILE", "/run/secrets/accounts.json"))
        for user in json.loads(path.read_text()):
            if conn.execute(
                "SELECT 1 FROM staff_users WHERE email=%s", (user["email"],)
            ).fetchone():
                continue
            conn.execute(
                "INSERT INTO staff_users(id,email,display_name,role,password_hash) VALUES(%s,%s,%s,%s,%s)",
                (
                    uuid4(),
                    user["email"],
                    user["display_name"],
                    user["role"],
                    PasswordHasher().hash(user["password"]),
                ),
            )
        print(
            "Migrations and account bootstrap complete; existing passwords preserved.", flush=True
        )


if __name__ == "__main__":
    migrate()
