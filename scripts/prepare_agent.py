"""Prepare only local agent identities/config. Does not read provider .env or authorize spending."""

import json
import os
import secrets
import subprocess
from pathlib import Path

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
tools = json.loads((ROOT / "infra/agent/plugin/tools.json").read_text())
names = [t["name"] for t in tools]
config = json.loads((ROOT / "infra/openclaw/phase0.json").read_text())
config["gateway"]["bind"] = "lan"
config["gateway"]["nodes"] = {"pairing": {"autoApproveLocal": True, "sshVerify": False}}
config["agents"]["entries"] = {
    "store": {
        "name": "Softline Store support",
        "workspace": "/home/node/.openclaw/workspace",
        "model": "polza/openai/gpt-6-luna-pro",
        "skills": [],
        "tools": {"allow": names, "codeMode": {"enabled": False}},
    }
}
config["agents"]["defaults"].update(
    {
        "model": "polza/openai/gpt-6-luna-pro",
        "timeoutSeconds": 120,
        "utilityModel": "",
        "maxConcurrent": 1,
    }
)
config["models"]["providers"] = {
    "polza": {
        "baseUrl": "http://provider:8000/v1",
        "api": "openai-completions",
        "apiKey": "${SUPPORT_PROVIDER_TOKEN}",
        "models": [
            {
                "id": "openai/gpt-6-luna-pro",
                "name": "GPT-6 Luna Pro via metered Polza",
                "reasoning": True,
                "input": ["text"],
                "contextWindow": 64000,
                "maxTokens": 4096,
                "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
            }
        ],
    }
}
config["plugins"] = {
    "allow": ["store-support"],
    "load": {"paths": ["/store-plugin"]},
    "entries": {"store-support": {"enabled": True}},
    "slots": {"memory": "none"},
}
config["tools"] = {"toolSearch": False, "codeMode": False, "allow": names}
(target / "openclaw.json").write_text(
    json.dumps(config, ensure_ascii=False, indent=2) + "\n"
)
print(
    "Local agent identity/config prepared. Spending remains controlled by PostgreSQL permits."
)
