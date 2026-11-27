#!/usr/bin/env python3
"""Create project-only credentials without printing or importing any existing key."""

import os
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.umask(0o077)
runtime = root / ".runtime"
runtime.mkdir(exist_ok=True)
runtime.chmod(0o700)
target = runtime / "phase0.env"
if not target.exists():
    with target.open("x") as out:
        out.write("OPENCLAW_GATEWAY_TOKEN=" + secrets.token_hex(32) + "\n")
target.chmod(0o600)
print("Project-only offline Gateway credential is ready (value not displayed).")
