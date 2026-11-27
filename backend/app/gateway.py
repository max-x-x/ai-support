"""Signed OpenClaw protocol v4 client; no model/provider implementation here."""

import asyncio
import base64
import contextlib
import json
import os
from pathlib import Path
from uuid import uuid4

from cryptography.hazmat.primitives.serialization import load_pem_private_key
from websockets.asyncio.client import connect


class GatewayError(RuntimeError):
    pass


def plain(message):
    content = (message or {}).get("content", "")
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in content if p.get("type") == "text")


class Gateway:
    def __init__(self):
        self.pending, self.terminals = {}, {}
        self.reader = self.ws = None
        self.challenge = asyncio.get_running_loop().create_future()

    async def open(self):
        url = os.environ.get("OPENCLAW_URL", "ws://gateway:18789")
        if url != "ws://gateway:18789":
            raise GatewayError("Gateway must be this local Compose service")
        self.ws = await connect(url, open_timeout=10, max_size=2 * 1024 * 1024, proxy=None)
        self.reader = asyncio.create_task(self.read())
        challenge = await asyncio.wait_for(self.challenge, 10)
        identity = json.loads(Path("/run/secrets/agent_device").read_text())
        token = os.environ["OPENCLAW_GATEWAY_TOKEN"]
        scopes = ["operator.read", "operator.write"]
        client = {"id": "cli", "version": "ai-support-phase3", "platform": "linux", "mode": "cli"}
        signed = "|".join(
            [
                "v3",
                identity["id"],
                "cli",
                "cli",
                "operator",
                ",".join(scopes),
                str(challenge["ts"]),
                token,
                challenge["nonce"],
                "linux",
                "",
            ]
        )
        key = load_pem_private_key(identity["privateKey"].encode(), password=None)
        signature = base64.urlsafe_b64encode(key.sign(signed.encode())).decode().rstrip("=")
        hello = await self.request(
            "connect",
            {
                "minProtocol": 4,
                "maxProtocol": 4,
                "client": client,
                "role": "operator",
                "scopes": scopes,
                "caps": [],
                "auth": {"token": token},
                "device": {
                    "id": identity["id"],
                    "publicKey": identity["publicKey"],
                    "signature": signature,
                    "signedAt": challenge["ts"],
                    "nonce": challenge["nonce"],
                },
            },
        )
        if hello.get("protocol") != 4:
            raise GatewayError("Unexpected Gateway protocol")
        return self

    async def read(self):
        try:
            async for raw in self.ws:
                frame = json.loads(raw)
                if frame.get("event") == "connect.challenge" and not self.challenge.done():
                    self.challenge.set_result(frame["payload"])
                elif frame.get("type") == "res":
                    future = self.pending.get(frame.get("id"))
                    if future and not future.done():
                        if frame.get("ok"):
                            future.set_result(frame.get("payload"))
                        else:
                            future.set_exception(
                                GatewayError(
                                    str(frame.get("error", {}).get("code", "rpc_rejected"))
                                )
                            )
                elif frame.get("event") == "chat":
                    payload = frame.get("payload", {})
                    if payload.get("state") in ("final", "error", "aborted"):
                        self.terminals[payload.get("runId")] = payload
        except Exception:  # noqa: BLE001 — transport boundary; never expose frames/tokens
            pass
        finally:
            for future in [self.challenge, *self.pending.values()]:
                if not future.done():
                    future.set_exception(GatewayError("gateway_disconnected"))

    async def request(self, method, params, timeout=15):
        request_id = str(uuid4())
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        try:
            await self.ws.send(
                json.dumps({"type": "req", "id": request_id, "method": method, "params": params})
            )
            return await asyncio.wait_for(future, timeout)
        finally:
            self.pending.pop(request_id, None)

    async def history(self, key):
        return await self.request("chat.history", {"sessionKey": key, "limit": 100})

    async def abort(self, turn):
        await self.request(
            "chat.abort",
            {
                "sessionKey": turn["session_key"],
                "agentId": "store",
                "runId": str(turn["id"]),
                "userInitiated": True,
            },
        )

    async def close(self):
        if self.ws:
            await self.ws.close()
        if self.reader:
            self.reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.reader
