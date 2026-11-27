"""Build a local source delivery bundle from an explicit allowlist; never publish."""

import argparse
import json
import re
import subprocess
import tarfile
from datetime import UTC, datetime

from local_stack import ROOT, LocalStack, digest, private_json

TOP = [
    "README.md",
    ".gitignore",
    ".env.example",
    "compose.app.yaml",
    "compose.server.yaml",
    "compose.ci.yaml",
    "compose.phase0.yaml",
    "compose.phase0-live.yaml",
]
TREES = [".github", "backend", "frontend", "infra", "scripts", "tests"]
DOCS = [
    "implementation-plan.md",
    "requirements.md",
    "architecture-decisions.md",
    "code-reuse.md",
    "phase-0-report.md",
    "phase-0-live-report.md",
    "phase-1-report.md",
    "phase-2-report.md",
    "phase-3-report.md",
    "phase-4-report.md",
    "phase-5-report.md",
    "phase-1-architecture.md",
    "phase-2-architecture.md",
    "phase-3-architecture.md",
    "phase-4-architecture.md",
    "phase-5-architecture.md",
    "phase-6-architecture.md",
    "phase-6-report.md",
    "phase-7-test-plan.md",
    "phase-7-report.md",
    "operations.md",
    "demo-script.md",
    "acceptance-matrix.md",
    "submission.md",
    "reviewer-guide.md",
    "pitch.md",
    "submission-report-2026-11-27.md",
    "review-fixes-report.md",
    "final-review-2026-11-27.md",
    "deployment-plan.md",
    "server-operations.md",
    "deployment-report-2026-11-27.md",
]
EXCLUDED = {
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    ".venv",
    ".git",
}


def source_files():
    result = [ROOT / p for p in TOP] + [ROOT / "docs" / p for p in DOCS]
    for folder in TREES:
        for path in (ROOT / folder).rglob("*"):
            if any(p in EXCLUDED for p in path.relative_to(ROOT).parts):
                continue
            if path.is_symlink():
                raise RuntimeError(
                    "Unexpected symlink in source allowlist: "
                    + str(path.relative_to(ROOT))
                )
            if (
                path.is_file()
                and path.suffix not in (".pyc", ".tsbuildinfo")
                and path.name != ".DS_Store"
            ):
                result.append(path)
    return sorted({p for p in result if p.is_file()})


def secret_values():
    values = set()
    for path in (ROOT / ".env", ROOT / ".runtime/app.env", ROOT / ".runtime/agent.env"):
        if path.exists():
            for line in path.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    if any(
                        word in k.upper()
                        for word in ("KEY", "TOKEN", "SECRET", "PASSWORD")
                    ):
                        v = v.strip().strip("\"'")
                        if len(v) >= 12:
                            values.add(v.encode())
    accounts = ROOT / ".runtime/accounts.json"
    if accounts.exists():
        values.update(a["password"].encode() for a in json.loads(accounts.read_text()))
    return values


def check_bytes(data, name, secrets):
    if any(value in data for value in secrets) or re.search(
        rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", data
    ):
        raise RuntimeError(
            "Credential material detected in " + name + "; values are not printed"
        )


def bundle():
    out = ROOT / "artifacts/phase7"
    out.mkdir(parents=True, exist_ok=True)
    files = source_files()
    secrets = secret_values()
    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "files": {},
        "excluded": [
            ".env",
            ".runtime",
            "data/raw",
            "data/private",
            "data/evaluation",
            "artifacts",
            "outputs",
            "docs/reference-bot-*",
        ],
    }
    target = out / "ai-support-source.tar.gz"
    temp = target.with_suffix(".partial")
    with tarfile.open(temp, "w:gz") as archive:
        for p in files:
            name = p.relative_to(ROOT).as_posix()
            check_bytes(p.read_bytes(), name, secrets)
            manifest["files"][name] = digest(p)
            archive.add(p, arcname=name, recursive=False)
    temp.replace(target)
    manifest["archive_sha256"] = digest(target)
    private_json(out / "source-manifest.json", manifest)
    print(
        json.dumps(
            {
                "files": len(files),
                "sha256": manifest["archive_sha256"],
                "path": str(target),
                "secrets_found": 0,
            }
        )
    )
    return target


def image_manifest():
    stack = LocalStack()
    tags = {
        "backend": "ai-support-app-backend:review-fixes",
        "web": "ai-support-app-web:review-fixes",
    }
    running = stack.images()
    result = {
        "created_at": datetime.now(UTC).isoformat(),
        "schema_versions": json.loads(
            stack.sql("SELECT jsonb_object_agg(version,sha256) FROM schema_migrations")
        ),
        "images": {},
    }
    for role, tag in tags.items():
        info = json.loads(
            subprocess.check_output(
                stack.docker + ["image", "inspect", tag], env=stack.env
            )
        )[0]
        result["images"][role] = {
            "tag": tag,
            **{k: info[k] for k in ("Id", "Architecture", "Os", "RepoDigests")},
        }
    for role in ("db", "gateway"):
        result["images"][role] = running[role]
    private_json(ROOT / "artifacts/phase7/images.json", result)
    return result


def scan_images():
    """Inspect our own built application files without starting a container."""
    stack = LocalStack()
    manifest = image_manifest()
    secrets = secret_values()
    results = {}
    for role in ("backend", "web"):
        image_id = manifest["images"][role]["Id"]
        for args in (
            ["image", "inspect", image_id],
            ["history", "--no-trunc", "--format", "{{json .}}", image_id],
        ):
            check_bytes(
                subprocess.check_output(stack.docker + args, env=stack.env),
                role + " image metadata",
                secrets,
            )
        cid = (
            subprocess.check_output(
                stack.docker
                + [
                    "create",
                    "--network",
                    "none",
                    "--label",
                    "ai-support-purpose=phase7-image-scan",
                    image_id,
                ],
                env=stack.env,
            )
            .decode()
            .strip()
        )
        checked = 0
        try:
            process = subprocess.Popen(
                stack.docker + ["export", cid], stdout=subprocess.PIPE, env=stack.env
            )
            try:
                with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
                    for member in archive:
                        if member.isfile() and member.name.startswith(
                            ("app/", "usr/share/nginx/html/", "etc/nginx/")
                        ):
                            check_bytes(
                                archive.extractfile(member).read(),
                                role + ":" + member.name,
                                secrets,
                            )
                            checked += 1
                if process.wait() != 0:
                    raise RuntimeError("Image export failed")
            finally:
                process.stdout.close()
                if process.poll() is None:
                    process.terminate()
                    process.wait()
        finally:
            subprocess.run(
                stack.docker + ["rm", cid],
                env=stack.env,
                check=True,
                stdout=subprocess.DEVNULL,
            )
        results[role] = {
            "image_id": image_id,
            "application_files_checked": checked,
            "known_credentials_found": 0,
        }
    private_json(ROOT / "artifacts/phase7/image-scan.json", results)
    print(
        "Own built application files and image metadata checked; known credentials/private keys absent"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["source", "build", "images", "scan"])
    args = parser.parse_args()
    if args.action == "build":
        LocalStack().run(["build", "api", "web"])
        image_manifest()
    elif args.action == "images":
        image_manifest()
    elif args.action == "scan":
        scan_images()
    else:
        bundle()
