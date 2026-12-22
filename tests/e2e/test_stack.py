"""End to end: the compose stack with sample data fills every dashboard panel.

Runs when BEACON_STACK=1 (CI's e2e job, or locally after `docker compose up`). Each Prometheus,
Tempo and Loki query on the dashboards is executed through Grafana's own datasource proxy.
"""

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.e2e.test_content import eventually

pytestmark = pytest.mark.skipif(os.environ.get("BEACON_STACK") != "1", reason="set BEACON_STACK=1")
GRAFANA = os.environ.get("BEACON_GRAFANA_URL", "http://localhost:3000")
OTLP = os.environ.get("BEACON_OTLP_URL", "http://localhost:4318")
DASHBOARDS = Path(__file__).resolve().parents[2] / "ops" / "grafana" / "dashboards"
VARS = {
    "$service": ".*",
    "$source": ".*",
    "$framework": ".*",
    "$evaluation": ".*",
    "$window": "15m",
    "$__rate_interval": "1m",
    "$__range": "15m",
    "$agent": ".*",
}


def _panels() -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for path in sorted(DASHBOARDS.glob("*.json")):
        board = json.loads(path.read_text())
        out += [(f"{board['uid']}:{p['title']}", p) for p in board["panels"] if p["type"] != "row"]
    return out


def _fill(query: str) -> str:
    for key in sorted(VARS, key=len, reverse=True):
        query = query.replace(key, VARS[key])
    return query


def _prom(client: httpx.Client, expr: str) -> int:
    r = client.get(f"{GRAFANA}/api/datasources/proxy/uid/prometheus/api/v1/query", params={"query": expr})
    r.raise_for_status()
    return len(r.json()["data"]["result"])


def _tempo(client: httpx.Client, query: str, wait_s: float = 60) -> int:
    """Tempo's ranged search sees a trace once its block is cut, so poll for a while."""
    deadline = time.monotonic() + wait_s
    while True:
        now = int(time.time())
        r = client.get(
            f"{GRAFANA}/api/datasources/proxy/uid/tempo/api/search",
            params={"q": query, "start": now - 3600, "end": now, "limit": 5},
        )
        r.raise_for_status()
        found = len(r.json().get("traces", []))
        if found or time.monotonic() > deadline:
            return found
        time.sleep(2)


def _loki(client: httpx.Client, expr: str) -> int:
    now = time.time_ns()
    r = client.get(
        f"{GRAFANA}/api/datasources/proxy/uid/loki/loki/api/v1/query_range",
        params={"query": expr, "start": now - 3600 * 10**9, "end": now, "limit": 5},
    )
    r.raise_for_status()
    return len(r.json()["data"]["result"])


@pytest.fixture(scope="module")
def client() -> httpx.Client:
    return httpx.Client(timeout=20)


@pytest.fixture(scope="module")
def trace_id(client: httpx.Client) -> str:
    """A scored agent run: the trace id of the newest evaluation event."""
    query = '{service_name=~".+"} | gen_ai_evaluation_name != ""'
    assert eventually(lambda: _loki(client, query) > 0, timeout=90)
    now = time.time_ns()
    r = client.get(
        f"{GRAFANA}/api/datasources/proxy/uid/loki/loki/api/v1/query_range",
        params={
            "query": query,
            "limit": 1,
            "start": now - 600 * 10**9,
            "end": now,
            "direction": "backward",
        },
    )
    r.raise_for_status()
    return str(r.json()["data"]["result"][0]["stream"]["trace_id"])


@pytest.mark.parametrize(("title", "panel"), _panels(), ids=[t for t, _ in _panels()])
def test_panel_has_data(title: str, panel: dict[str, Any], client: httpx.Client, trace_id: str) -> None:
    VARS["$trace_id"] = trace_id
    for t in panel["targets"]:
        uid = t["datasource"]["uid"]
        if uid == "prometheus":
            expr = _fill(t["expr"])
            assert eventually(lambda expr=expr: _prom(client, expr) > 0, timeout=90), expr
        elif uid == "tempo":
            query = _fill(t["query"])
            if re.fullmatch(r"[0-9a-f]{16,32}", query):
                r = client.get(f"{GRAFANA}/api/datasources/proxy/uid/tempo/api/v2/traces/{query}")
                assert r.status_code == 200, query
            else:
                assert _tempo(client, query.split(" | select")[0]) > 0, query
        elif uid == "loki":
            expr = _fill(t["expr"])
            assert eventually(lambda expr=expr: _loki(client, expr) > 0, timeout=90), expr


def _claude_code_events() -> dict[str, Any]:
    body = json.loads((DASHBOARDS.parents[2] / "fixtures" / "claude-code-events" / "logs.json").read_text())
    now = str(time.time_ns())
    for rl in body["resourceLogs"]:
        for sl in rl["scopeLogs"]:
            for record in sl["logRecords"]:
                record["timeUnixNano"] = record["observedTimeUnixNano"] = now
    return body


def test_claude_code_events_reach_the_overview_token_panels(client: httpx.Client) -> None:
    """Claude Code without beta tracing: its recorded events fill the same token panels as spans.

    The panel uses increase(), which needs two samples of the counter, so the events are sent
    repeatedly, as a running Claude Code would.
    """
    board = json.loads((DASHBOARDS / "agent-overview.json").read_text())
    tokens = next(p for p in board["panels"] if p["title"] == "Tokens")
    only_events = 'beacon_source="claude-code-events"'
    expr = _fill(tokens["targets"][0]["expr"]).replace('beacon_source=~".*"', only_events)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        client.post(f"{OTLP}/v1/logs", json=_claude_code_events()).raise_for_status()
        if _prom(client, expr) > 0:
            break
        time.sleep(5)
    assert _prom(client, expr) > 0, expr


def _shift_ns(shift: str) -> int:
    """A Grafana time shift such as "-5m" or "1h", in nanoseconds."""
    match = re.fullmatch(r"(-?)(\d+)([smhd])", shift)
    assert match, shift
    sign, amount, unit = match.groups()
    seconds = int(amount) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    return (-1 if sign else 1) * seconds * 10**9


def _root_span(client: httpx.Client, trace_id: str) -> tuple[str, int, int]:
    """The run's root span: its service name, start and end in nanoseconds."""
    r = client.get(f"{GRAFANA}/api/datasources/proxy/uid/tempo/api/v2/traces/{trace_id}")
    r.raise_for_status()
    for resource_spans in r.json()["trace"]["resourceSpans"]:
        attrs = {a["key"]: a["value"].get("stringValue") for a in resource_spans["resource"]["attributes"]}
        for scope_spans in resource_spans["scopeSpans"]:
            for span in scope_spans["spans"]:
                if not span.get("parentSpanId"):
                    service = str(attrs["service.name"])
                    return service, int(span["startTimeUnixNano"]), int(span["endTimeUnixNano"])
    raise AssertionError(f"no root span in {trace_id}")


def test_span_logs_link_finds_the_run_logs_across_services(client: httpx.Client, trace_id: str) -> None:
    """Run the query Grafana's "Logs for this span" builds, over the window it builds, as Grafana does."""
    r = client.get(f"{GRAFANA}/api/datasources/uid/tempo")
    r.raise_for_status()
    link = r.json()["jsonData"]["tracesToLogsV2"]
    assert link["datasourceUid"] == "loki"
    assert link["customQuery"] is True
    assert "${__trace.traceId}" in link["query"]

    service, start, end = _root_span(client, trace_id)
    r = client.get(
        f"{GRAFANA}/api/datasources/proxy/uid/loki/loki/api/v1/query_range",
        params={
            "query": link["query"].replace("${__trace.traceId}", trace_id),
            "start": start + _shift_ns(link["spanStartTimeShift"]),
            "end": end + _shift_ns(link["spanEndTimeShift"]),
            "limit": 50,
        },
    )
    r.raise_for_status()
    streams = r.json()["data"]["result"]
    assert streams, f"no logs for trace {trace_id}"
    assert all(s["stream"]["trace_id"] == trace_id for s in streams)
    assert any(s["stream"]["service_name"] != service for s in streams), "only the span's own service"
