"""Conformance: recorded SDK telemetry in, normalised GenAI names out, through the real collector."""

import json
import re
import time
from collections.abc import Callable
from typing import Any

import pytest

from beacon.adapters.collector import CollectorNormaliser
from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.otlp_json import encode_evaluations, parse_traces
from beacon.application.conformance import RunConformance
from beacon.domain.conformance import check_spans
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.spans import Span, StatusCode
from tests.conftest import ROOT

pytestmark = pytest.mark.collector
FIXTURES = sorted(p.name for p in (ROOT / "fixtures").iterdir() if (p / "fixture.json").exists())
NATIVE = {"pydantic-ai", "vercel-ai-otel"}


@pytest.mark.parametrize("name", FIXTURES)
def test_fixture_conforms_and_matches_golden(
    name: str, collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    fixture = next(f for f in fixtures.all() if f.name == name)
    outcome = RunConformance(collector, fixtures).check(fixture)
    assert outcome.report.violations == ()
    assert outcome.report.missing_operations == frozenset()
    assert outcome.actual == fixture.expected


def test_at_least_four_sdks_conform(collector: CollectorNormaliser, fixtures: FixtureDirectory) -> None:
    outcomes = RunConformance(collector, fixtures).run()
    assert sum(o.passed for o in outcomes) >= 4


@pytest.mark.parametrize("name", sorted(set(FIXTURES) - NATIVE))
def test_raw_output_of_non_native_sdks_does_not_conform(name: str, fixtures: FixtureDirectory) -> None:
    """The checks have teeth: without the rules these fixtures fail."""
    fixture = next(f for f in fixtures.all() if f.name == name)
    report = check_spans(name, parse_traces(fixture.payload), fixture.meta.operations)
    assert not report.passed


def test_google_adk_needs_no_rule_of_its_own(fixtures: FixtureDirectory) -> None:
    """ADK emits GenAI spans natively: before the collector, only content it records by default
    is out of line, and no rule file matches its tracer."""
    fixture = next(f for f in fixtures.all() if f.name == "google-adk")
    report = check_spans("google-adk", parse_traces(fixture.payload), fixture.meta.operations)
    assert report.missing_operations == frozenset()
    assert {v.rule for v in report.violations} == {"content-recorded"}
    rules = "".join(p.read_text() for p in (ROOT / "collector" / "rules").glob("*.yaml"))
    assert "gcp.vertex.agent" not in rules
    assert fixture.expected is not None
    assert {s["attributes"]["beacon.source"] for s in fixture.expected} == {"gcp.vertex.agent"}


def test_generate_content_spans_get_latency_and_cost(
    collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    """ADK's inference spans are generate_content; they count like chat spans once priced."""
    fixture = next(f for f in fixtures.all() if f.name == "google-adk")
    priced = json.loads(json.dumps(fixture.payload).replace("gemini-2.5-flash", "gpt-4o-mini"))
    spans = collector.normalise(_with_trace_id(priced, "9a" * 16))
    calls = [s for s in spans if s.operation == "generate_content"]
    assert len(calls) == 2
    assert all(isinstance(s.attributes.get("beacon.cost.usd"), float) for s in calls)

    def generate_content_points() -> list[dict[str, Any]]:
        return [
            dp
            for body in collector.output_metrics()
            for rm in body["resourceMetrics"]
            for sm in rm["scopeMetrics"]
            for m in sm["metrics"]
            if m["name"] == "gen_ai.client.operation.duration"
            for dp in m["histogram"]["dataPoints"]
            if {"key": "gen_ai.operation.name", "value": {"stringValue": "generate_content"}}
            in dp["attributes"]
        ]

    _wait_for(lambda: bool(generate_content_points()))
    assert generate_content_points()


def _metric_names(collector: CollectorNormaliser) -> set[str]:
    return {
        m["name"]
        for body in collector.output_metrics()
        for rm in body["resourceMetrics"]
        for sm in rm["scopeMetrics"]
        for m in sm["metrics"]
    }


def _wait_for(predicate: Any, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not predicate():
        time.sleep(0.1)


def test_metrics_are_derived_from_normalised_spans(
    collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    for fixture in fixtures.all():
        collector.normalise(fixture.payload)
    wanted = {
        "gen_ai.client.operation.duration",
        "gen_ai.client.inference.usage.input_tokens",
        "gen_ai.client.inference.usage.output_tokens",
        "gen_ai.client.inference.time_to_first_chunk",
        "gen_ai.execute_tool.duration",
        "gen_ai.invoke_agent.duration",
        "beacon.gen_ai.cost",
        "beacon.voice.stt.latency",
        "beacon.voice.eou.latency",
        "beacon.voice.llm.latency",
        "beacon.voice.tts.latency",
        "beacon.voice.turn.latency",
    }
    _wait_for(lambda: wanted <= _metric_names(collector))
    assert wanted <= _metric_names(collector)


def test_evaluation_events_become_scores_by_commit(collector: CollectorNormaliser) -> None:
    result = EvaluationResult("task_success", 0.8, "ab" * 16, "cd" * 8, "deadbee", time.time_ns())
    collector.post("/v1/logs", encode_evaluations([result], {"service.name": "evals"}))
    _wait_for(lambda: "beacon.evaluation.score" in _metric_names(collector))
    points = [
        dp
        for body in collector.output_metrics()
        for rm in body["resourceMetrics"]
        for sm in rm["scopeMetrics"]
        for m in sm["metrics"]
        if m["name"] == "beacon.evaluation.score"
        for dp in m["histogram"]["dataPoints"]
    ]
    commits = {
        a["value"]["stringValue"]
        for dp in points
        for a in dp["attributes"]
        if a["key"] == "vcs.ref.head.revision"
    }
    assert "deadbee" in commits


def test_content_is_kept_only_when_capture_is_switched_on(
    fixtures: FixtureDirectory, collector: CollectorNormaliser
) -> None:
    fixture = next(f for f in fixtures.all() if f.name == "pydantic-ai")
    assert "gen_ai.input.messages" in json.dumps(fixture.payload)
    default = collector.normalise(fixture.payload)
    assert not any("gen_ai.input.messages" in s.attributes for s in default)
    with CollectorNormaliser(env={"BEACON_CAPTURE_CONTENT": "true"}) as capturing:
        kept = capturing.normalise(fixture.payload)
    assert any("gen_ai.input.messages" in s.attributes for s in kept)


def _with_trace_id(payload: dict[str, Any], trace_id: str) -> dict[str, Any]:
    return json.loads(re.sub(r'"traceId": "[0-9a-f]{32}"', f'"traceId": "{trace_id}"', json.dumps(payload)))


def _only_spans(payload: dict[str, Any], keep: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    copy = json.loads(json.dumps(payload))
    for rs in copy["resourceSpans"]:
        for ss in rs["scopeSpans"]:
            ss["spans"] = [s for s in ss["spans"] if keep(s)]
    return copy


def _tool_spans(spans: list[Span]) -> list[Span]:
    return [s for s in spans if s.operation == "execute_tool"]


def test_claude_tool_failure_is_lifted_onto_the_execute_tool_span(
    collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    fixture = next(f for f in fixtures.all() if f.name == "claude-agent-sdk-tool-error")
    payload = _with_trace_id(fixture.payload, "1f" * 16)
    (tool,) = _tool_spans(collector.normalise(payload))
    assert tool.attributes["error.type"] == "tool_error"
    assert tool.status is StatusCode.ERROR


def test_lift_holds_when_parent_and_child_arrive_in_separate_requests(
    collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    """Claude Code exports in batches; groupbytrace joins the trace before the rules run."""
    fixture = next(f for f in fixtures.all() if f.name == "claude-agent-sdk-tool-error")
    payload = _with_trace_id(fixture.payload, "2e" * 16)
    child = _only_spans(payload, lambda s: s["name"] == "claude_code.tool.execution")
    rest = _only_spans(payload, lambda s: s["name"] != "claude_code.tool.execution")
    collector.post("/v1/traces", child)
    (tool,) = _tool_spans(collector.normalise(rest))
    assert tool.attributes["error.type"] == "tool_error"


def test_successful_claude_tool_keeps_no_error(
    collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    fixture = next(f for f in fixtures.all() if f.name == "claude-agent-sdk")
    payload = _with_trace_id(fixture.payload, "3d" * 16)
    (tool,) = _tool_spans(collector.normalise(payload))
    assert "error.type" not in tool.attributes
    assert tool.status is not StatusCode.ERROR


def test_tool_error_rate_needs_only_the_execute_tool_histogram(
    collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    fixture = next(f for f in fixtures.all() if f.name == "claude-agent-sdk-tool-error")
    collector.normalise(_with_trace_id(fixture.payload, "4c" * 16))

    def failed_points() -> list[dict[str, Any]]:
        return [
            dp
            for body in collector.output_metrics()
            for rm in body["resourceMetrics"]
            for sm in rm["scopeMetrics"]
            for m in sm["metrics"]
            if m["name"] == "gen_ai.execute_tool.duration"
            for dp in m["histogram"]["dataPoints"]
            if {"key": "error.type", "value": {"stringValue": "tool_error"}} in dp["attributes"]
        ]

    _wait_for(lambda: bool(failed_points()))
    assert failed_points()
    assert "beacon.gen_ai.tool.errors" not in _metric_names(collector)


VOICE_STAGES = ("stt", "eou", "llm", "tts", "turn")
PIPECAT_CONTENT = ("input", "output", "transcript", "text")


@pytest.mark.parametrize(("name", "trace_id"), [("livekit-agents", "6a" * 16), ("pipecat", "5b" * 16)])
def test_each_voice_stage_is_read_from_one_span_per_turn(
    name: str, trace_id: str, collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    """Both recordings hold one turn, so no stage latency may be counted twice."""
    fixture = next(f for f in fixtures.all() if f.name == name)
    spans = collector.normalise(_with_trace_id(fixture.payload, trace_id))
    for stage in VOICE_STAGES:
        carriers = [s.name for s in spans if f"beacon.voice.{stage}.latency" in s.attributes]
        assert len(carriers) <= 1, f"{stage} latency on {carriers}"
    assert sum(f"beacon.voice.{stage}.latency" in s.attributes for s in spans for stage in VOICE_STAGES) >= 4


def test_pipecat_content_is_kept_only_when_capture_is_switched_on(
    collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    fixture = next(f for f in fixtures.all() if f.name == "pipecat")
    raw = {k for s in parse_traces(fixture.payload) for k in s.attributes}
    assert set(PIPECAT_CONTENT) <= raw
    dropped = collector.normalise(_with_trace_id(fixture.payload, "7f" * 16))
    assert not any(key in s.attributes for s in dropped for key in PIPECAT_CONTENT)
    with CollectorNormaliser(env={"BEACON_CAPTURE_CONTENT": "true"}) as capturing:
        kept = capturing.normalise(_with_trace_id(fixture.payload, "8e" * 16))
    assert {k for s in kept for k in s.attributes} >= set(PIPECAT_CONTENT)
