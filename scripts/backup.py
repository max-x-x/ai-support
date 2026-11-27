"""Back up only ai-support-app into a private local directory. No restore command."""

import argparse
import os
from datetime import UTC, datetime

from local_stack import ROOT, LocalStack, digest, fingerprint, private_json


def backup():
    os.umask(0o077)
    stack = LocalStack()
    stack.container("worker")
    # A restore never resumes uncertain model runs. Reject a busy source instead
    # of changing its ownership or attempting to reconcile remote paid requests.
    busy = stack.sql(
        "SELECT (SELECT count(*) FROM agent_turns WHERE status IN ('queued','running')) + (SELECT count(*) FROM provider_requests WHERE mode='polza' AND cost_rub IS NULL) + (SELECT count(*) FROM import_runs WHERE status IN ('queued','running')) + (SELECT count(*) FROM update_jobs WHERE status IN ('queued','fetching','importing'))"
    )
    if busy != "0":
        raise SystemExit(
            "Wait for local model/import jobs to finish before taking this backup"
        )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    base = ROOT / ".runtime/backups"
    base.mkdir(exist_ok=True, mode=0o700)
    target = base / (stamp + ".partial")
    target.mkdir(mode=0o700)
    before = fingerprint(stack)
    files = {}
    for name, args in (
        (
            "support.dump",
            [
                "exec",
                "-T",
                "db",
                "pg_dump",
                "-U",
                "support_owner",
                "-d",
                "support",
                "--format=custom",
                "--no-owner",
                "--no-privileges",
            ],
        ),
        (
            "updates.tar.gz",
            ["exec", "-T", "worker", "tar", "-czf", "-", "-C", "/updates", "."],
        ),
        (
            "imports.tar.gz",
            ["exec", "-T", "worker", "tar", "-czf", "-", "-C", "/imports", "."],
        ),
    ):
        path = target / name
        with path.open("wb") as stream:
            stack.run(args, stdout=stream)
            stream.flush()
            os.fsync(stream.fileno())
        files[name] = {"bytes": path.stat().st_size, "sha256": digest(path)}
        print(f"Saved {name}: {path.stat().st_size} bytes", flush=True)
    after = fingerprint(stack)
    # A concurrent writer would make the independent before/after comparison
    # ambiguous. The dump remains private but is not marked a verified backup.
    if before != after:
        raise SystemExit(
            "Source changed during backup; partial directory kept, no verified manifest"
        )
    private_json(
        target / "manifest.json",
        {
            "format": 1,
            "created_at": stamp,
            "source_project": "ai-support-app",
            "database": "support",
            "files": files,
            "fingerprint": before,
            "images": stack.images(),
            "runtime_secrets_included": False,
            "database_auth_hashes_included": True,
            "gateway_state_included": False,
            "note": "DB is authoritative; restore closes permits, invalidates sessions, advances owner epochs. New gateway and runtime secrets must be generated separately.",
        },
    )
    target.rename(base / stamp)
    result = base / stamp
    private_json(
        ROOT / "artifacts/phase7/backup-reference.json",
        {
            "path": str(result),
            "manifest_sha256": digest(result / "manifest.json"),
            "files": files,
            "fingerprint": before,
        },
    )
    print("Verified private backup: " + str(result), flush=True)
    return result


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    backup()
