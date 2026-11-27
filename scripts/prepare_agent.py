"""Prepare only local agent identities/config. Does not read provider .env or authorize spending."""

import json
import os
import secrets
import subprocess
from pathlib import Path

from agent_config import build_config

ROOT = Path(__file__).resolve().parents[1]
target = ROOT / ".runtime/agent"
os.umask(0o077)
target.mkdir(parents=True, exist_ok=True)
target.chmod(0o700)
env = ROOT / ".runtime/agent.env"
if not env.exists():
    env.write_text(
        "\n".join(
            name + "=" + secrets.token_hex(32)
            for name in (
                "OPENCLAW_GATEWAY_TOKEN",
                "SUPPORT_INTERNAL_TOKEN",
                "SUPPORT_PROVIDER_TOKEN",
            )
        )
        + "\n"
    )
env.chmod(0o600)
device = target / "device.json"
if not device.exists():
    code = """const {generateKeyPairSync,createHash}=require('node:crypto');
const {publicKey,privateKey}=generateKeyPairSync('ed25519');
const raw=publicKey.export({format:'der',type:'spki'}).subarray(-32);
process.stdout.write(JSON.stringify({id:createHash('sha256').update(raw).digest('hex'),publicKey:raw.toString('base64url'),privateKey:privateKey.export({format:'pem',type:'pkcs8'})}));"""
    device.write_bytes(subprocess.check_output(["node", "-e", code]))
device.chmod(0o600)
key = target / "polza.key"
if not key.exists():
    key.write_text("")
key.chmod(0o600)
config = build_config(ROOT)
(target / "openclaw.json").write_text(
    json.dumps(config, ensure_ascii=False, indent=2) + "\n"
)
print(
    "Local agent identity/config prepared. Spending remains controlled by PostgreSQL permits."
)
