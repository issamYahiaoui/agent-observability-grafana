"""End to end: the provisioned alert rules fire for agents in trouble, and only for those.

Needs BEACON_STACK=1. Every agent here has a name of its own, so sample data cannot fire for it.
"""

import os
import time
import uuid
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from beacon.adapters.otlp_json import encode_traces
from tests.e2e.test_agents import GRAFANA
from tests.e2e.test_content import OTLP, eventually
from tests.factories import agent, chat, tool

pytestmark = pytest.mark.skipif(os.environ.get("BEACON_STACK") != "1", reason="set BEACON_STACK=1")


def _send(name: str, *, calls: int = 1, failed: bool = False, tokens: int = 10) -> None:
    """One run of `name` that makes the same tool call `calls` times."""
    trace_id, root, now = uuid.uuid4().hex, uuid.uuid4().hex[:16], time.time_ns()
    place: dict[str, Any] = {"trace_id": trace_id, "resource": {"service.name": name}}
    run = agent(name, extra={"error.type": "Timeout"} if failed else {}).with_changes(
        span_id=root, start_ns=now - 10**9, end_ns=now, **place
    )
    steps = [chat(extra={"gen_ai.usage.input_tokens": tokens})]
    steps += [tool(extra={"gen_ai.tool.call.arguments": '{"q": "same"}'})] * calls
    children = [
        step.with_changes(
            span_id=uuid.uuid4().hex[:16],
            parent_span_id=root,
            start_ns=now - 10**9 + n * 10**6,
            end_ns=now - 10**9 + (n + 1) * 10**6,
            **place,
        )
        for n, step in enumerate(steps)
    ]
    httpx.post(f"{OTLP}/v1/traces", json=encode_traces([run, *children]), timeout=30).raise_for_status()


def _runs_counted(name: str) -> float:
    r = httpx.get(
        f"{GRAFANA}/api/datasources/proxy/uid/prometheus/api/v1/query",
        params={"query": f'sum(gen_ai_invoke_agent_duration_seconds_count{{service_name="{name}"}})'},
        timeout=30,
    )
    result = r.raise_for_status().json()["data"]["result"]
    return float(result[0]["value"][1]) if result else 0


def _firing(name: str) -> dict[str, dict[str, str]]:
    """The annotations of every alert that fires for `name`, by rule."""
    r = httpx.get(f"{GRAFANA}/api/prometheus/grafana/api/v1/alerts", timeout=30)
    return {
        a["labels"]["alertname"]: a["annotations"]
        for a in r.raise_for_status().json()["data"]["alerts"]
        if name in a["labels"].values() and a["state"] == "Alerting"
    }


def _link(annotations: dict[str, str]) -> dict[str, str]:
    url = urlsplit(annotations["conversations"])
    assert url.path == "/a/issamyahiaoui-beacon-app/conversations"
    return {key: values[0] for key, values in parse_qs(url.query).items()}


def test_alerts_fire_for_agents_in_trouble_and_not_for_a_healthy_one() -> None:
    suffix = uuid.uuid4().hex[:8]
    healthy, looping, failing = f"healthy-{suffix}", f"looping-{suffix}", f"failing & costly-{suffix}"

    _send(looping, calls=5)
    # Prometheus needs a first value before it can see an increase.
    _send(healthy)
    _send(failing, failed=True, tokens=20_000_000)
    assert eventually(lambda: _runs_counted(healthy) == 1 and _runs_counted(failing) == 1, timeout=90)
    for _ in range(8):
        _send(healthy)
        _send(failing, failed=True, tokens=20_000_000)

    expected = {"Agent runs are failing", "Agent runs are expensive"}
    assert eventually(lambda: set(_firing(failing)) == expected, timeout=180), _firing(failing)
    assert eventually(lambda: set(_firing(looping)) == {"An agent is stuck in a loop"}, timeout=90)
    assert _firing(healthy) == {}

    window = {"from": "now-1h", "to": "now"}
    alerts = _firing(failing)
    assert _link(alerts["Agent runs are failing"]) == {
        "agent": failing,
        "service": failing,
        "errors": "true",
        **window,
    }
    assert _link(alerts["Agent runs are expensive"]) == {"service": failing, **window}
    assert _link(_firing(looping)["An agent is stuck in a loop"]) == {
        "agent": looping,
        "finding": "repeated_tool_call",
        **window,
    }
