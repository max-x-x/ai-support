#!/usr/bin/env python3
"""Prepare a bounded live permit only when explicitly requested; never prints keys."""

import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import secrets
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
MODEL = "openai/gpt-6-luna-pro"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorize-live", action="store_true", required=True)
    parser.parse_args()
    values = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    if values.get("LLM_PROVIDER") != "polza" or values.get("LLM_MODEL") != MODEL:
        raise SystemExit("Unexpected provider/model; no fallback is permitted.")
    if values.get("POLZA_BASE_URL") not in ("", "https://polza.ai/api/v1"):
        raise SystemExit("Only the verified official Polza endpoint is allowed.")
    budget = Decimal(values["LIVE_TEST_BUDGET_RUB"])
    if not budget.is_finite() or budget <= 0 or not values.get("POLZA_API_KEY"):
        raise SystemExit("A positive finite budget and a new key are required.")
    os.umask(0o077)
    p = ROOT / ".runtime/live"
    p.mkdir(parents=True, exist_ok=True)
    p.chmod(0o700)
    permit = p / "permit.json"
    if not permit.exists():
        permit.write_text(
            json.dumps(
                {
                    "runId": str(uuid.uuid4()),
                    "authorizedBudgetRub": str(budget),
                    "capMicroRub": int(min(budget, Decimal(150)) * 1_000_000),
                    "expiresAt": int((time.time() + 7200) * 1000),
                    "model": MODEL,
                    "providerRoute": "openai",
                },
                indent=2,
            )
            + "\n"
        )
    else:
        existing = json.loads(permit.read_text())
        if Decimal(existing["authorizedBudgetRub"]) != budget or existing[
            "expiresAt"
        ] < int(time.time() * 1000):
            raise SystemExit(
                "Existing permit differs or expired; refusing to reset its spending ledger."
            )
    if not (p / "compose.env").exists():
        (p / "compose.env").write_text(
            "OPENCLAW_GATEWAY_TOKEN="
            + secrets.token_hex(32)
            + "\nPHASE0_BRIDGE_TOKEN="
            + secrets.token_hex(32)
            + "\n"
        )
    (p / "polza.key").write_text(values["POLZA_API_KEY"])
    config = json.loads((ROOT / "infra/openclaw/phase0.json").read_text())
    ref = "polza/" + MODEL
    config["agents"]["entries"]["store-probe"]["model"] = ref
    config["agents"]["entries"]["store-probe"]["name"] = (
        "Store Phase 0 — Polza live verification"
    )
    config["agents"]["defaults"].update({"model": ref, "timeoutSeconds": 180})
    config["models"]["providers"] = {
        "polza": {
            "baseUrl": "http://polza-bridge:8080/v1",
            "api": "openai-completions",
            "apiKey": "${PHASE0_BRIDGE_TOKEN}",
            "models": [
                {
                    "id": MODEL,
                    "name": "GPT-6 Luna Pro via Polza",
                    "reasoning": True,
                    "input": ["text"],
                    "contextWindow": 1050000,
                    "maxTokens": 4096,
                    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
                }
            ],
        }
    }
    (p / "openclaw.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n"
    )
    for file in p.iterdir():
        if file.is_file():
            file.chmod(0o600)
    print(
        f"Live profile prepared for {MODEL}; authorized {budget} RUB; pilot cap {min(budget, Decimal(150))} RUB. Key not displayed."
    )


if __name__ == "__main__":
    main()
