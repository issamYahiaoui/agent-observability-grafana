"""Claude Code without beta tracing: recorded metrics and events in, GenAI metrics out.

The recording in fixtures/claude-code-events holds what `claude -p` exports with
CLAUDE_CODE_ENABLE_TELEMETRY=1 and the OTLP metrics and logs exporters on: the claude_code.*
counters and the claude_code.* events. The collector derives the dashboards' metrics from the
api_request and tool_result events; the counters in the same recording are the cross-check.
"""

import copy
import json
import time
from collections.abc import Callable
from typing import Any

import pytest

from beacon.adapters.collector import CollectorNormaliser
from tests.conftest import ROOT

pytestmark = pytest.mark.collector
FIXTURE = ROOT / "fixtures" / "claude-code-events"
SOURCE = "claude-code-events"
TOKEN_TYPES = {
    "gen_ai.client.inference.usage.input_tokens": ("input", "cacheRead", "cacheCreation"),
    "gen_ai.client.inference.usage.output_tokens": ("output",),
    "gen_ai.client.inference.usage.cache_read.input_tokens": ("cacheRead",),
}


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURE / name).read_text())


def _value(v: dict[str, Any]) -> Any:
    return next(iter(v.values())) if v else None


def _attrs(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {a["key"]: _value(a["value"]) for a in items}


def _events(service: str, mutate: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """The recorded events under their own service name, stamped now, optionally changed."""
    body = copy.deepcopy(_load("logs.json"))
    now = str(time.time_ns())
    for rl in body["resourceLogs"]:
        for a in rl["resource"]["attributes"]:
            if a["key"] == "service.name":
                a["value"] = {"stringValue": service}
        for sl in rl["scopeLogs"]:
            for record in sl["logRecords"]:
                record["timeUnixNano"] = record["observedTimeUnixNano"] = now
                if mutate:
                    mutate(record)
    return body


def _derived(collector: CollectorNormaliser, service: str) -> dict[tuple[str, str], Any]:
    """Latest cumulative value per (metric, sorted attributes) for one service's derived points."""
    latest: dict[tuple[str, str], tuple[int, Any]] = {}
    for body in collector.output_metrics():
        for rm in body["resourceMetrics"]:
            if _attrs(rm["resource"]["attributes"]).get("service.name") != service:
                continue
            for sm in rm["scopeMetrics"]:
                for m in sm["metrics"]:
                    kind = "sum" if "sum" in m else "histogram"
                    for dp in m[kind]["dataPoints"]:
                        attrs = _attrs(dp["attributes"])
                        if attrs.get("beacon.source") != SOURCE:
                            continue
                        key = (m["name"], json.dumps(attrs, sort_keys=True))
                        value: Any = (
                            {"count": int(dp["count"]), "sum": round(dp["sum"], 9)}
                            if kind == "histogram"
                            else round(float(dp.get("asDouble", dp.get("asInt", 0))), 9)
                        )
                        stamp = int(dp["timeUnixNano"])
                        if key not in latest or stamp >= latest[key][0]:
                            latest[key] = (stamp, value)
    return {k: v for k, (_, v) in latest.items()}


def _wait(collector: CollectorNormaliser, service: str, names: set[str]) -> dict[tuple[str, str], Any]:
    deadline = time.monotonic() + 15
    while True:
        found = _derived(collector, service)
        if names <= {name for name, _ in found} or time.monotonic() > deadline:
            return found
        time.sleep(0.2)


def _snapshot(found: dict[tuple[str, str], Any]) -> list[dict[str, Any]]:
    return [
        {"name": name, "attributes": json.loads(attrs), "value": value}
        for (name, attrs), value in sorted(found.items())
    ]


def _counter_totals() -> dict[str, float]:
    """claude_code.token.usage by type and claude_code.cost.usage, summed over the recording."""
    totals: dict[str, float] = {}
    for rm in _load("metrics.json")["resourceMetrics"]:
        for sm in rm["scopeMetrics"]:
            for m in sm["metrics"]:
                for dp in m.get("sum", {}).get("dataPoints", []):
                    value = float(dp.get("asDouble", dp.get("asInt", 0)))
                    if m["name"] == "claude_code.token.usage":
                        kind = _attrs(dp["attributes"])["type"]
                        totals[kind] = totals.get(kind, 0) + value
                    elif m["name"] == "claude_code.cost.usage":
                        totals["cost"] = totals.get("cost", 0) + value
    return totals


def test_recording_has_the_counters_and_events_and_no_identifiers() -> None:
    metrics, logs = _load("metrics.json"), _load("logs.json")
    scopes = [sm for rm in metrics["resourceMetrics"] for sm in rm["scopeMetrics"]]
    names = {m["name"] for sm in scopes for m in sm["metrics"]}
    assert {"claude_code.token.usage", "claude_code.cost.usage"} <= names
    events = [
        _attrs(r["attributes"]).get("event.name")
        for rl in logs["resourceLogs"]
        for sl in rl["scopeLogs"]
        for r in sl["logRecords"]
    ]
    assert events.count("api_request") == 2
    assert events.count("tool_result") == 1
    text = json.dumps(metrics) + json.dumps(logs)
    for key in ("session.id", "user.email", "user.id", "user.account_uuid", "organization.id"):
        assert f'"{key}"' not in text


def test_events_become_the_dashboards_metrics(collector: CollectorNormaliser) -> None:
    service = "claude-code-golden"
    collector.post("/v1/metrics", _load("metrics.json"))
    collector.post("/v1/logs", _events(service))
    names = {e["name"] for e in json.loads((FIXTURE / "expected.json").read_text())}
    assert _snapshot(_wait(collector, service, names)) == json.loads((FIXTURE / "expected.json").read_text())


def test_derived_totals_match_claude_codes_own_counters(collector: CollectorNormaliser) -> None:
    service = "claude-code-totals"
    collector.post("/v1/logs", _events(service))
    found = _wait(collector, service, {*TOKEN_TYPES, "beacon.gen_ai.cost"})
    by_name = {name: value for (name, _), value in found.items()}
    counters = _counter_totals()
    for name, kinds in TOKEN_TYPES.items():
        assert by_name[name] == sum(counters[k] for k in kinds), name
    assert by_name["beacon.gen_ai.cost"] == pytest.approx(counters["cost"])


def test_events_inside_a_trace_are_left_to_the_spans(collector: CollectorNormaliser) -> None:
    """With beta tracing on, events carry the trace id and the spans already count the call."""

    def in_trace(record: dict[str, Any]) -> None:
        record["traceId"], record["spanId"] = "9a" * 16, "9b" * 8

    collector.post("/v1/logs", _events("claude-code-traced", in_trace))
    collector.post("/v1/logs", _events("claude-code-untraced"))
    _wait(collector, "claude-code-untraced", {"gen_ai.client.operation.duration"})
    assert _derived(collector, "claude-code-traced") == {}


def test_failed_tool_result_carries_error_type(collector: CollectorNormaliser) -> None:
    def fail(record: dict[str, Any]) -> None:
        attrs = record["attributes"]
        if _attrs(attrs).get("event.name") == "tool_result":
            for a in attrs:
                if a["key"] == "success":
                    a["value"] = {"stringValue": "false"}
            attrs.append({"key": "error_type", "value": {"stringValue": "Error:ENOENT"}})

    service = "claude-code-tool-error"
    collector.post("/v1/logs", _events(service, fail))
    found = _wait(collector, service, {"gen_ai.execute_tool.duration"})
    tool = [json.loads(a) for name, a in found if name == "gen_ai.execute_tool.duration"]
    assert tool == [{"beacon.source": SOURCE, "error.type": "Error:ENOENT", "gen_ai.tool.name": "Read"}]
