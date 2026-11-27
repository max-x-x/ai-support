import json

import httpx

from app import provider


async def test_live_stream_keeps_tools_and_billing_but_discards_reasoning(monkeypatch):
    events = [
        {
            "id": "synthetic-id",
            "model": provider.MODEL,
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "role": "assistant",
                        "reasoning_content": "PRIVATE_REASONING",
                        "reasoning": "PRIVATE_REASONING",
                        "reasoning_details": [{"text": "PRIVATE_REASONING"}],
                    },
                }
            ],
        },
        {
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call-1",
                                "type": "function",
                                "function": {
                                    "name": "support_product",
                                    "arguments": '{"offer_id":"19574"}',
                                },
                            }
                        ]
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        },
        {
            "choices": [
                {
                    "index": 0,
                    "delta": {"content": '{"kind":"clarify","text":"Уточните задачу"}'},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "cost_rub": "0.003",
                "prompt_tokens_details": {"cached_tokens": 50, "reasoning": "PRIVATE_REASONING"},
                "completion_tokens_details": {"reasoning_tokens": 12, "text": "PRIVATE_REASONING"},
            },
        },
    ]
    payload = "".join("data: " + json.dumps(e) + "\n\n" for e in events) + "data: [DONE]\n\n"
    real = httpx.AsyncClient
    monkeypatch.setattr(
        provider.httpx,
        "AsyncClient",
        lambda **kw: real(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, content=payload)),
            **kw,
        ),
    )
    monkeypatch.setattr(provider.Path, "read_text", lambda self: "synthetic-key")
    settled = []
    first = []

    async def settle(*args):
        settled.append(args)

    async def content(rid):
        first.append(rid)

    monkeypatch.setattr(provider, "settle", settle)
    monkeypatch.setattr(provider, "first_content", content)
    forwarded = "".join([chunk async for chunk in provider.live_stream({}, "request-1")])
    assert "PRIVATE_REASONING" not in forwarded and "PRIVATE_REASONING" not in str(settled)
    assert "support_product" in forwarded and "offer_id" in forwarded and "[DONE]" in forwarded
    assert first == ["request-1"]
    assert settled[0][1] == "completed"
    assert settled[0][2]["cost_rub"] == "0.003"
    assert settled[0][2]["completion_tokens_details"] == {"reasoning_tokens": 12}


def test_usage_rejects_malformed_counters_without_inventing_zero():
    assert provider.public_usage(None) == {}
    assert (
        provider.public_usage(
            {
                "prompt_tokens": True,
                "completion_tokens": -1,
                "total_tokens": "100",
                "cost_rub": "NaN",
                "prompt_tokens_details": "PRIVATE",
            }
        )
        == {}
    )
    assert provider.public_usage({"prompt_tokens": 0, "cost_rub": "0"}) == {
        "prompt_tokens": 0,
        "cost_rub": "0",
    }
