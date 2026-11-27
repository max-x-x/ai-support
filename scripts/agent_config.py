"""Build the common bounded Store agent configuration."""

import json


def build_config(root):
    tools = json.loads((root / "infra/agent/plugin/tools.json").read_text())
    names = [t["name"] for t in tools]
    config = json.loads((root / "infra/openclaw/phase0.json").read_text())
    config["gateway"]["bind"] = "lan"
    config["gateway"]["nodes"] = {
        "pairing": {"autoApproveLocal": True, "sshVerify": False}
    }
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
    return config
