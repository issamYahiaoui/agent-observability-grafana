"""End to end: the plugin's Agents page counts what the overview dashboard counts.

The page reads runs from Tempo and the dashboard reads metrics from Prometheus. Needs BEACON_STACK=1 and
the sample data service.
"""

import os
import time
import uuid
from typing import Any

import httpx
import pytest

from beacon.adapters.otlp_json import encode_traces
from tests.e2e.test_content import OTLP, TEMPO, eventually
from tests.factories import agent, chat

GRAFANA = os.environ.get("BEACON_GRAFANA_URL", "http://localhost:3000")

pytestmark = pytest.mark.skipif(os.environ.get("BEACON_STACK") != "1", reason="set BEACON_STACK=1")


def _versions() -> set[str]:
    r = httpx.get(
        f"{TEMPO}/api/v2/search/tag/span.beacon.agent.version_hash/values",
        params={"q": '{ resource.service.name = "pydantic-ai-demo" }'},
        timeout=30,
    )
    r.raise_for_status()
    return {v["value"] for v in r.json()["tagValues"]}


def test_one_sample_agent_shows_up_in_two_versions() -> None:
    assert eventually(lambda: len(_versions()) == 2, timeout=90)


def _send(service: str, failed: bool) -> None:
    trace_id, root, now = uuid.uuid4().hex, uuid.uuid4().hex[:16], time.time_ns()
    run = agent(extra={"error.type": "Timeout"} if failed else {})
    times: dict[str, Any] = {
        "trace_id": trace_id,
        "start_ns": now - 10**9,
        "end_ns": now,
        "resource": {"service.name": service},
    }
    call = chat().with_changes(span_id=uuid.uuid4().hex[:16], parent_span_id=root)
    spans = [run.with_changes(span_id=root, **times), call.with_changes(**times)]
    httpx.post(f"{OTLP}/v1/traces", json=encode_traces(spans), timeout=30).raise_for_status()


def _from_tempo(service: str) -> tuple[int, int, float]:
    query = (
        f'{{ resource.service.name = "{service}" }}'
        " | select(span.gen_ai.operation.name, span.error.type, span.beacon.cost.usd)"
    )
    r = httpx.get(f"{TEMPO}/api/search", params={"q": query, "limit": 50, "spss": 10}, timeout=30)
    r.raise_for_status()
    spans = [
        {a["key"]: next(iter(a["value"].values())) for a in span.get("attributes", [])}
        for trace in r.json().get("traces", [])
        for found in trace["spanSets"]
        for span in found["spans"]
    ]
    runs = [s for s in spans if s["gen_ai.operation.name"] == "invoke_agent"]
    cost = sum(float(s.get("beacon.cost.usd", 0)) for s in spans)
    return len(runs), sum(1 for s in runs if s.get("error.type")), round(cost, 9)


def _from_prometheus(service: str) -> tuple[int, int, float]:
    def total(metric: str, more: str = "") -> float:
        query = f'sum({metric}{{service_name="{service}"{more}}})'
        url = f"{GRAFANA}/api/datasources/proxy/uid/prometheus/api/v1/query"
        result = httpx.get(url, params={"query": query}, timeout=30).json()["data"]["result"]
        return float(result[0]["value"][1]) if result else 0

    runs = "gen_ai_invoke_agent_duration_seconds_count"
    return (
        int(total(runs)),
        int(total(runs, ',error_type!=""')),
        round(total("beacon_gen_ai_cost_USD_total"), 9),
    )


def test_tempo_and_prometheus_agree_on_runs_errors_and_cost() -> None:
    service = f"agents-{uuid.uuid4().hex[:8]}"
    for failed in (False, False, True):
        _send(service, failed)
    assert eventually(lambda: _from_tempo(service)[:2] == (3, 1), timeout=60), _from_tempo(service)
    assert _from_tempo(service)[2] > 0
    assert eventually(lambda: _from_prometheus(service) == _from_tempo(service), timeout=60), (
        _from_prometheus(service),
        _from_tempo(service),
    )
