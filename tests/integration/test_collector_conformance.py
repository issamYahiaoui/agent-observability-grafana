"""Conformance: recorded SDK telemetry in, normalised GenAI names out, through the real collector."""

import json
import time
from typing import Any

import pytest

from beacon.adapters.collector import CollectorNormaliser
from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.otlp_json import encode_evaluations, parse_traces
from beacon.application.conformance import RunConformance
from beacon.domain.conformance import check_spans
from beacon.domain.evaluation import EvaluationResult
from tests.conftest import ROOT

pytestmark = pytest.mark.collector
FIXTURES = sorted(p.name for p in (ROOT / "fixtures").iterdir() if (p / "fixture.json").exists())
NATIVE = {"pydantic-ai", "vercel-ai-otel", "livekit-agents", "pipecat"}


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
