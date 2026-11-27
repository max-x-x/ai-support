"""Isolated acceptance/recovery. Restore can NEVER target ai-support-app."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from local_stack import ACCEPTANCE, ROOT, LocalStack, digest, fingerprint, private_json
from release import bundle


def isolated_networks(config):
    # Explicit local subnets avoid exhausting Docker's automatic /16 pool.
    # Docker rejects overlaps; no existing network or daemon setting is changed.
    for name, subnet in [("backend", "10.253.177.0/24"), ("edge", "10.253.178.0/24")]:
        config["networks"][name]["ipam"] = {"config": [{"subnet": subnet}]}


def extract(archive, target):
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tarfile.open(archive) as source:
        members = source.getmembers()
        for m in members:
            p = PurePosixPath(m.name)
            if p.is_absolute() or ".." in p.parts or not (m.isfile() or m.isdir()):
                raise RuntimeError("Unsafe archive member")
        source.extractall(target, filter="data")


def init():
    os.umask(0o077)
    if ACCEPTANCE.exists():
        raise SystemExit("Acceptance already exists; refusing to overwrite its data")
    archive = bundle()
    ACCEPTANCE.mkdir(mode=0o700)
    private_json(
        ACCEPTANCE / "owner.json",
        {
            "project": "ai-support-acceptance",
            "created_at": datetime.now(UTC).isoformat(),
            "archive_sha256": digest(archive),
        },
    )
    root = ACCEPTANCE / "src"
    extract(archive, root)
    for script in ("prepare_app.py", "prepare_agent.py"):
        subprocess.run(
            [sys.executable, str(root / "scripts" / script)], cwd=root, check=True
        )
    env = root / ".runtime/app.env"
    env.write_text(env.read_text().replace("APP_PORT=21880", "APP_PORT=21980"))
    stack = LocalStack(True)
    rendered = subprocess.check_output(
        stack.command[:-1]
        + [str(root / "compose.app.yaml"), "config", "--format", "json"],
        cwd=root,
        env=stack.env,
    )
    config = json.loads(rendered)
    images = json.loads((ROOT / "artifacts/phase7/images.json").read_text())["images"]
    for service in ("api", "worker", "provider", "migrate"):
        config["services"][service]["image"] = images["backend"]["Id"]
        config["services"][service].pop("build", None)
    for service, role in [
        ("web", "web"),
        ("db", "db"),
        ("gateway", "gateway"),
        ("agent-init", "gateway"),
    ]:
        config["services"][service]["image"] = images[role]["Id"]
        config["services"][service].pop("build", None)
    for service in config["services"].values():
        if "image" in service:
            service["pull_policy"] = "never"
        for mount in service.get("volumes", []):
            if mount["type"] == "bind" and not Path(
                mount["source"]
            ).resolve().is_relative_to(root):
                raise RuntimeError(
                    "Acceptance bind mount escapes its own source directory"
                )
    config["services"]["web"]["ports"] = [
        {
            "target": 8080,
            "published": "21980",
            "host_ip": "127.0.0.1",
            "protocol": "tcp",
        }
    ]
    # No external provider key or outbound network for application jobs in this drill.
    for service in ("worker", "provider"):
        config["services"][service]["networks"] = {"backend": {}}
    for item in config["volumes"].values():
        if not item["name"].startswith("ai-support-acceptance_"):
            raise RuntimeError("Unexpected shared volume")
    if (root / ".runtime/agent/polza.key").read_bytes():
        raise RuntimeError("Acceptance must start without a paid key")
    isolated_networks(config)
    private_json(ACCEPTANCE / "compose.json", config)
    print(
        "Prepared independent source, credentials, gateway identity, volumes and port 21980"
    )


def up():
    stack = LocalStack(True)
    stack.run(["up", "-d", "--no-build", "--wait", "db"])
    stack.run(["run", "--rm", "--no-deps", "migrate"])
    stack.sql("UPDATE update_schedules SET enabled=false")
    stack.run(["up", "-d", "--no-build", "--wait", "--wait-timeout", "150"])
    private_json(ROOT / "artifacts/phase7/clean-state.json", fingerprint(stack))


def refresh():
    """Refresh only the isolated code/images, preserving its credentials and data."""
    stack = LocalStack(True)
    archive = bundle()
    extract(archive, stack.root)
    config_path = ACCEPTANCE / "compose.json"
    config = json.loads(config_path.read_text())
    images = json.loads((ROOT / "artifacts/phase7/images.json").read_text())["images"]
    for service in ("api", "worker", "provider", "migrate"):
        config["services"][service]["image"] = images["backend"]["Id"]
    config["services"]["web"]["image"] = images["web"]["Id"]
    private_json(config_path, config)
    stack.run(["up", "-d", "--no-build", "--wait", "--wait-timeout", "150"])
    private_json(
        ROOT / "artifacts/phase7/acceptance-release.json",
        {"archive_sha256": digest(archive), "images": stack.images()},
    )


def restore(path):
    os.umask(0o077)
    stack = LocalStack(True)
    if stack.project != "ai-support-acceptance" or stack.root != ACCEPTANCE / "src":
        raise RuntimeError("Restore is restricted to the separate acceptance project")
    path = path.resolve()
    if not path.is_relative_to(ROOT / ".runtime/backups") or path.is_symlink():
        raise RuntimeError("Only this project private backups can be restored")
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest["format"] != 1 or manifest["source_project"] != "ai-support-app":
        raise RuntimeError("Unknown backup origin/format")
    for name in ("support.dump", "imports.tar.gz", "updates.tar.gz"):
        if (path / name).is_symlink() or digest(path / name) != manifest["files"][name][
            "sha256"
        ]:
            raise RuntimeError("Backup checksum mismatch: " + name)
    marker = ACCEPTANCE / "restore-started.json"
    if marker.exists():
        raise RuntimeError(
            "Restore was already attempted; do not reset or overwrite it"
        )
    private_json(
        marker, {"backup": str(path), "started_at": datetime.now(UTC).isoformat()}
    )
    stack.container("db")
    stack.container("worker")
    stack.run(["stop", "api", "worker", "gateway", "provider"])
    # Preserve the fresh database instead of deleting anything. The main project's
    # database and volumes never appear in any restore command.
    stack.sql(
        "ALTER DATABASE support RENAME TO support_before_restore; CREATE DATABASE support TEMPLATE template0;",
        database="postgres",
    )
    with (path / "support.dump").open("rb") as source:
        stack.run(
            [
                "exec",
                "-T",
                "db",
                "pg_restore",
                "-U",
                "support_owner",
                "--dbname=support",
                "--no-owner",
                "--no-privileges",
                "--exit-on-error",
                "--single-transaction",
            ],
            stdin=source,
        )
    restored = fingerprint(stack)
    if restored != manifest["fingerprint"]:
        raise RuntimeError(
            "Restored database differs from the verified source fingerprint"
        )
    staging = ACCEPTANCE / "restore-files"
    extract(path / "imports.tar.gz", staging / "imports")
    extract(path / "updates.tar.gz", staging / "updates")
    shutil.copytree(
        staging / "imports", stack.root / ".runtime/imports", dirs_exist_ok=True
    )
    stack.run(["cp", str(staging / "updates") + "/.", "worker:/updates"])
    # No in-flight model request is silently replayed; old browser tokens become
    # invalid and every future gateway conversation gets a fresh epoch/session.
    stack.sql("""BEGIN;
      UPDATE agent_control SET enabled=false,revision=revision+1,changed_at=now();
      UPDATE agent_permits SET closed=true;
      UPDATE agent_turns SET status='cancelled',cancel_requested=true,error_code='local_restore',finished_at=now() WHERE status IN ('queued','running');
      UPDATE conversations SET owner_epoch=owner_epoch+1,revision=revision+1,status=CASE WHEN status='bot_active' THEN 'waiting_for_manager' ELSE status END;
      UPDATE staff_sessions SET revoked=true;
      UPDATE client_sessions SET expires_at=least(expires_at,now());
      UPDATE update_schedules SET enabled=false;
      COMMIT; ANALYZE;""")
    stack.run(["run", "--rm", "--no-deps", "migrate"])
    stack.run(["up", "-d", "--no-build", "--wait", "--wait-timeout", "150"])
    # All stored file references must be present and match their immutable hash.
    refs = json.loads(
        stack.sql(
            "SELECT coalesce(jsonb_agg(source_metadata),'[]') FROM import_runs WHERE source_metadata ? 'filename' AND status='succeeded'"
        )
    )
    checked = 0
    for r in refs:
        base = staging / ("updates" if r.get("storage") == "updates" else "imports")
        f = (base / r["filename"]).resolve()
        if (
            not f.is_relative_to(base.resolve())
            or not f.is_file()
            or digest(f) != r["sha256"]
        ):
            raise RuntimeError("Restored source file failed verification")
        checked += 1
    private_json(
        ROOT / "artifacts/phase7/restore-result.json",
        {
            "database_equal_before_reset": True,
            "restored": restored,
            "source_files_verified": checked,
            "sessions_expired": True,
            "ai_enabled": False,
            "paid_key_present": False,
            "old_database_preserved": "support_before_restore",
        },
    )
    print(
        "Restore verified; sessions expired, epochs advanced, AI off. Original local stand untouched."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["init", "up", "refresh", "restore", "status", "stop"]
    )
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    if args.action == "init":
        init()
    elif args.action == "up":
        up()
    elif args.action == "refresh":
        refresh()
    elif args.action == "restore":
        if not args.backup:
            parser.error("--backup is required")
        restore(args.backup)
    elif args.action == "status":
        LocalStack(True).run(["ps", "-a"])
    else:
        LocalStack(True).run(["stop"])
