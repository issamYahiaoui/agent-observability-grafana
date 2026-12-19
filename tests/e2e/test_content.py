"""End to end: whole messages in Loki, through the collector and `beacon serve`.

Needs the compose stack started with BEACON_CAPTURE_CONTENT=true, and BEACON_STACK=1.
"""

import json
import os
import subprocess
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from beacon.adapters.otlp_json import encode_traces
from beacon.domain.spans import Span
from tests.factories import agent, chat

pytestmark = pytest.mark.skipif(os.environ.get("BEACON_STACK") != "1", reason="set BEACON_STACK=1")
OTLP = os.environ.get("BEACON_OTLP_URL", "http://localhost:4318")
LOKI = os.environ.get("BEACON_LOKI_URL", "http://localhost:3100")
TEMPO = os.environ.get("BEACON_TEMPO_URL", "http://localhost:3200")
GRAFANA = os.environ.get("BEACON_GRAFANA_URL", "http://localhost:3000")


def _send(text: str, conversation: str) -> str:
    """One agent run whose prompt is `text`; returns its trace id."""
    trace_id, now = uuid.uuid4().hex, time.time_ns()
    prompt = json.dumps([{"role": "user", "parts": [{"type": "text", "content": text}]}])
    shared: dict[str, Any] = {"gen_ai.conversation.id": conversation}
    run: list[Span] = [
        s.with_changes(
            trace_id=trace_id,
            span_id=uuid.uuid4().hex[:16],
            start_ns=now - 10**9,
            end_ns=now,
        )
        for s in (agent(extra=shared), chat(extra={**shared, "gen_ai.input.messages": prompt}))
    ]
    run[1] = run[1].with_changes(parent_span_id=run[0].span_id)
    httpx.post(f"{OTLP}/v1/traces", json=encode_traces(run), timeout=30).raise_for_status()
    return trace_id


def content_of(trace_id: str) -> str:
    """The run's messages as the plugin reads them: found by trace id, parts joined in order."""
    r = httpx.get(
        f"{LOKI}/loki/api/v1/query_range",
        params={
            "query": f'{{service_name="beacon-content"}} | trace_id="{trace_id}"',
            "start": time.time_ns() - 3600 * 10**9,
            "end": time.time_ns() + 10**9,
            "limit": 100,
        },
        timeout=30,
    )
    r.raise_for_status()
    lines = [
        (int(stream["stream"]["part"]), json.loads(body)["content"])
        for stream in r.json()["data"]["result"]
        for _, body in stream["values"]
    ]
    return "".join(content for _, content in sorted(lines))


def eventually(check: Callable[[], bool], timeout: float = 45) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.5)
    return False


def _trace(trace_id: str) -> httpx.Response:
    return httpx.get(f"{TEMPO}/api/v2/traces/{trace_id}", timeout=10)


@pytest.mark.parametrize("size", [5_000, 300_000])
def test_a_message_is_read_back_whole_by_trace_id(size: int) -> None:
    text = f"start {uuid.uuid4().hex} " + "é\n" * (size // 2) + " end"
    trace_id = _send(text, uuid.uuid4().hex)
    assert eventually(lambda: content_of(trace_id) == text), f"{len(content_of(trace_id))} of {len(text)}"


def test_the_trace_store_gets_the_run_without_its_text() -> None:
    secret = f"phrase-{uuid.uuid4().hex}"
    trace_id = _send(secret, uuid.uuid4().hex)
    assert eventually(lambda: "invoke_agent" in _trace(trace_id).text)
    assert "chat gpt-4o-mini" in _trace(trace_id).text
    assert secret not in _trace(trace_id).text
    assert eventually(lambda: content_of(trace_id) == secret)


def _signal_loki(signal: str) -> None:
    command = ["docker", "compose", "exec", "-T", "lgtm", "sh", "-c"]
    find = (
        "for p in /proc/[0-9]*; do "
        'case "$(readlink $p/exe)" in */loki/loki) kill -$0 ${p#/proc/};; esac; done'
    )
    subprocess.run([*command, find, signal], check=True, capture_output=True)


def test_traces_keep_flowing_while_loki_is_stuck_and_messages_follow_later() -> None:
    _signal_loki("STOP")
    try:
        secret = f"phrase-{uuid.uuid4().hex}"
        trace_id = _send(secret, uuid.uuid4().hex)
        assert eventually(lambda: "invoke_agent" in _trace(trace_id).text, timeout=20)
    finally:
        _signal_loki("CONT")
    assert eventually(lambda: content_of(trace_id) == secret, timeout=90)


def test_loki_takes_a_request_to_delete_one_conversation() -> None:
    """The command in the README. Loki applies it to queries within 5 minutes, too long to wait here."""
    selector = f'{{service_name="beacon-content"}} | conversation_id="{uuid.uuid4().hex}"'
    start = str(int(time.time()) - 3600)
    r = httpx.post(f"{LOKI}/loki/api/v1/delete", params={"query": selector, "start": start})
    assert r.status_code == 204, r.text
    assert selector in [d["query"] for d in httpx.get(f"{LOKI}/loki/api/v1/delete").json()]
