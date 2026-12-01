"""A scripted OpenAI Chat Completions endpoint served through an in-process httpx transport.

The SDKs under test talk to it exactly as they would to the real API, so the telemetry they
emit is the telemetry they would emit in production, without a network call or an API key.
"""

import json
from typing import Any

import httpx

MODEL = "gpt-4o-mini"


def _tool_call_turn(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": f"call_{tool}",
                "type": "function",
                "function": {"name": tool, "arguments": json.dumps(arguments)},
            }
        ],
    }


def scripted_transport(tool: str, arguments: dict[str, Any], answer: str) -> httpx.MockTransport:
    """First request asks for one tool call; every later request returns the final answer."""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        first = calls["n"] == 1
        message = _tool_call_turn(tool, arguments) if first else {"role": "assistant", "content": answer}
        body = {
            "id": f"chatcmpl-{calls['n']}",
            "object": "chat.completion",
            "created": 1764590400,
            "model": MODEL,
            "choices": [
                {"index": 0, "message": message, "finish_reason": "tool_calls" if first else "stop"}
            ],
            "usage": {
                "prompt_tokens": 120 if first else 160,
                "completion_tokens": 18 if first else 24,
                "total_tokens": 138 if first else 184,
                "prompt_tokens_details": {"cached_tokens": 0 if first else 96},
            },
        }
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler)
