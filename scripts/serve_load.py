"""Loads `beacon serve` with agent runs as fast as it takes them, for the numbers in docs/kubernetes.md.

Each run has 8 spans: an agent, four model calls that repeat the growing history, and three tool calls,
with messages of 2 kB. Usage: python scripts/serve_load.py http://localhost:4320 [seconds] [senders]
"""

import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from beacon.adapters.otlp_json import encode_traces
from beacon.domain.spans import AttributeValue, Span

RUNS_PER_REQUEST = 20


def _said(role: str, **part: Any) -> dict[str, Any]:
    return {"role": role, "parts": [part]}


def _run() -> list[Span]:
    trace_id, now, key = uuid.uuid4().hex, time.time_ns(), uuid.uuid4().hex
    text = (f"{key} " + "the agent looks at the order and decides what to do next " * 40)[:2000]

    def span(n: int, operation: str, **attributes: AttributeValue) -> Span:
        shared: dict[str, AttributeValue] = {
            "gen_ai.operation.name": operation,
            "gen_ai.conversation.id": key,
            "gen_ai.agent.name": "load",
        }
        named = {name.replace("__", "."): value for name, value in attributes.items()}
        start = now - 10**9 + n * 10**7
        parent = "" if n == 0 else f"{1:016x}"
        return Span(
            trace_id, f"{n + 1:016x}", parent, operation, "load", start, start + 10**6, shared | named
        )

    spans = [span(0, "invoke_agent")]
    history = [_said("user", type="text", content=text)]
    for turn in range(4):
        call = {"type": "tool_call", "id": f"call_{turn}", "name": "look_up", "arguments": {"n": turn}}
        reply = (
            _said("assistant", type="text", content=f"done {text}")
            if turn == 3
            else _said("assistant", **call)
        )
        chat: dict[str, AttributeValue] = {
            "gen_ai__request__model": "gpt-4o-mini",
            "gen_ai__usage__input_tokens": 500 * (turn + 1),
            "gen_ai__input__messages": json.dumps(history),
            "gen_ai__output__messages": json.dumps([reply]),
        }
        spans.append(span(2 * turn + 1, "chat", **chat))
        if turn == 3:
            break
        result = f"{turn} {text}"
        spans.append(
            span(
                2 * turn + 2,
                "execute_tool",
                gen_ai__tool__name="look_up",
                gen_ai__tool__call__id=f"call_{turn}",
                gen_ai__tool__call__arguments=json.dumps({"n": turn}),
                gen_ai__tool__call__result=result,
            )
        )
        history += [reply, _said("tool", type="tool_call_response", id=f"call_{turn}", response=result)]
    return spans


def main() -> None:
    url, seconds, senders = sys.argv[1], float([*sys.argv, "30"][2]), int([*sys.argv, "30", "4"][3])
    end = time.monotonic() + seconds

    def send(_: int) -> tuple[int, int, int]:
        spans = size = refused = 0
        with httpx.Client(timeout=60) as client:
            while time.monotonic() < end:
                batch = [s for _ in range(RUNS_PER_REQUEST) for s in _run()]
                body = json.dumps(encode_traces(batch)).encode()
                r = client.post(
                    f"{url}/v1/traces", content=body, headers={"content-type": "application/json"}
                )
                if r.is_success:
                    spans, size = spans + len(batch), size + len(body)
                else:
                    refused += 1
        return spans, size, refused

    started = time.monotonic()
    with ThreadPoolExecutor(senders) as pool:
        done = list(pool.map(send, range(senders)))
    took = time.monotonic() - started
    spans, size, refused = (sum(column) for column in zip(*done, strict=True))
    print(
        f"{spans / took:,.0f} spans/s, {size / took / 1e6:.1f} MB/s, {refused} requests refused, {took:.0f} s"
    )


if __name__ == "__main__":
    main()
