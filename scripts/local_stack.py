"""Strictly local project helpers. Never inherit a remote Docker context."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOCKET = Path.home() / ".orbstack/run/docker.sock"
ACCEPTANCE = ROOT / ".runtime/acceptance"


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def private_json(path, value):
    path = Path(path)
    with path.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    path.chmod(0o600)


class LocalStack:
    def __init__(self, acceptance=False):
        if not SOCKET.resolve().is_socket():
            raise RuntimeError("The explicit local OrbStack Unix socket is required")
        self.project = "ai-support-acceptance" if acceptance else "ai-support-app"
        self.root = ACCEPTANCE / "src" if acceptance else ROOT
        self.env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("COMPOSE_", "DOCKER_"))
        }
        for name in ("app.env", "agent.env"):
            for line in (self.root / ".runtime" / name).read_text().splitlines():
                if line and not line.startswith("#"):
                    key, value = line.split("=", 1)
                    self.env[key] = value
        self.docker = ["docker", "--host", "unix://" + str(SOCKET.resolve())]
        self.command = self.docker + [
            "compose",
            "--project-name",
            self.project,
            "--env-file",
            str(self.root / ".runtime/app.env"),
            "--env-file",
            str(self.root / ".runtime/agent.env"),
            "-f",
            str(
                ACCEPTANCE / "compose.json" if acceptance else ROOT / "compose.app.yaml"
            ),
        ]
        if acceptance and not (ACCEPTANCE / "owner.json").is_file():
            raise RuntimeError("Acceptance owner marker missing")

    def run(self, args, **kwargs):
        return subprocess.run(
            self.command + args, cwd=self.root, env=self.env, check=True, **kwargs
        )

    def read(self, args):
        return self.run(args, stdout=subprocess.PIPE).stdout

    def container(self, service):
        ids = self.read(["ps", "--all", "--quiet", service]).decode().split()
        if len(ids) != 1:
            raise RuntimeError(
                f"Expected exactly one local {service} in {self.project}"
            )
        label = (
            subprocess.check_output(
                self.docker
                + [
                    "inspect",
                    "--format",
                    '{{index .Config.Labels "com.docker.compose.project"}}',
                    ids[0],
                ],
                env=self.env,
            )
            .decode()
            .strip()
        )
        if label != self.project:
            raise RuntimeError("Container project label mismatch")
        return ids[0]

    def sql(self, query, database="support"):
        self.container("db")
        return (
            self.run(
                [
                    "exec",
                    "-T",
                    "db",
                    "psql",
                    "-X",
                    "-qAt",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-U",
                    "support_owner",
                    "-d",
                    database,
                ],
                input=query.encode(),
                stdout=subprocess.PIPE,
            )
            .stdout.decode()
            .strip()
        )

    def images(self):
        result = {}
        for service in ("db", "api", "worker", "web", "provider", "gateway"):
            cid = self.container(service)
            image_id = (
                subprocess.check_output(
                    self.docker + ["inspect", "--format", "{{.Image}}", cid],
                    env=self.env,
                )
                .decode()
                .strip()
            )
            info = json.loads(
                subprocess.check_output(
                    self.docker + ["image", "inspect", image_id], env=self.env
                )
            )[0]
            result[service] = {
                k: info[k] for k in ("Id", "Architecture", "Os", "RepoDigests")
            }
        return result


FINGERPRINT_SQL = """
SELECT jsonb_build_object(
 'messages',(SELECT jsonb_build_object('count',count(*),'hash',md5(coalesce(string_agg(id::text||':'||md5(body),'|' ORDER BY id),''))) FROM messages),
 'documents',(SELECT jsonb_build_object('count',count(*),'hash',md5(coalesce(string_agg(id::text||':'||pdf_sha256,'|' ORDER BY id),''))) FROM sales_documents),
 'documents_valid',(SELECT coalesce(bool_and(encode(sha256(pdf),'hex')=pdf_sha256),true) FROM sales_documents),
 'catalog',(SELECT jsonb_build_object('count',count(*),'hash',md5(coalesce(string_agg(import_id::text||':'||offer_id||':'||content_hash,'|' ORDER BY import_id,offer_id),''))) FROM catalog_offers),
 'knowledge',(SELECT jsonb_build_object('count',count(*),'hash',md5(coalesce(string_agg(import_id::text||':'||chunk_id||':'||content_hash,'|' ORDER BY import_id,chunk_id),''))) FROM knowledge_chunks),
 'heads',(SELECT jsonb_object_agg(kind,import_id) FROM data_heads),
 'polza',(SELECT jsonb_build_object('requests',count(*),'cost',sum(cost_rub)::text,'unknown',count(*) FILTER(WHERE cost_rub IS NULL)) FROM provider_requests WHERE mode='polza'),
 'migrations',(SELECT jsonb_object_agg(version,sha256) FROM schema_migrations)
);
"""


def fingerprint(stack):
    return json.loads(stack.sql(FINGERPRINT_SQL))
