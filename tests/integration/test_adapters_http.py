"""One integration test per HTTP adapter, against in-process fakes of the real endpoints."""

import json
import sys
import types

import httpx
import pytest

from beacon.adapters.otlp_http import OtlpHttpSink
from beacon.adapters.otlp_json import encode_traces
from beacon.adapters.scorers import TrailScorer, TrailUnavailableError
from beacon.adapters.tempo import AGENT_RUNS, TempoTraceSource
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.trajectory import trajectory_from_spans
from tests.factories import agent, chat, tool


def test_otlp_sink_posts_traces_and_logs_as_json() -> None:
    seen: list[tuple[str, dict[str, object]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})

    sink = OtlpHttpSink("http://collector:4318/", httpx.Client(transport=httpx.MockTransport(handler)))
    sink.send_traces([chat()])
    sink.send_traces([])
    sink.send_evaluations([EvaluationResult("x", 1.0, "1" * 32, "2" * 16, "c", 1)], {"service.name": "s"})
    assert [path for path, _ in seen] == ["/v1/traces", "/v1/logs"]
    assert "resourceSpans" in seen[0][1]
    assert "resourceLogs" in seen[1][1]


def test_otlp_sink_raises_on_rejection() -> None:
    sink = OtlpHttpSink(
        "http://c", httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(400)))
    )
    with pytest.raises(httpx.HTTPStatusError):
        sink.send_traces([chat()])


def test_tempo_source_searches_with_traceql_and_fetches_each_trace() -> None:
    trace = encode_traces([agent(), chat(), tool()])
    # Tempo can return ids as base64; the adapter converts them to hex
    for rs in trace["resourceSpans"]:
        for ss in rs["scopeSpans"]:
            for s in ss["spans"]:
                s["traceId"] = "EREREREREREREREREREREQ=="
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/search":
            return httpx.Response(200, json={"traces": [{"traceID": "11" * 16}]})
        return httpx.Response(200, json={"trace": trace})

    source = TempoTraceSource(
        "http://tempo:3200", httpx.Client(transport=httpx.MockTransport(handler)), clock=lambda: 10_000
    )
    (run,) = source.agent_runs(since_s=600, limit=5)
    assert requests[0].url.params["q"] == AGENT_RUNS
    assert (requests[0].url.params["start"], requests[0].url.params["end"]) == ("9400", "10000")
    assert requests[1].url.path == f"/api/v2/traces/{'11' * 16}"
    assert {s.trace_id for s in run} == {"11" * 16}


def test_trail_scorer_calls_the_configured_entry_point_with_c1() -> None:
    module = types.ModuleType("fake_trail")
    received: list[dict[str, object]] = []

    def score(c1: dict[str, object]) -> list[dict[str, object]]:
        received.append(c1)
        return [{"name": "goal_reached", "score": 1, "label": "pass"}]

    module.score = score  # type: ignore[attr-defined]
    sys.modules["fake_trail"] = module
    trajectory = trajectory_from_spans([agent(), chat(), tool()])
    assert trajectory is not None
    (result,) = TrailScorer("fake_trail:score").score(trajectory)
    assert (result.name, result.value, result.label) == ("goal_reached", 1.0, "pass")
    assert received[0]["schema_version"] == "1"


def test_trail_scorer_reports_a_missing_package() -> None:
    with pytest.raises(TrailUnavailableError):
        TrailScorer("agent_trajectory_evals_not_installed:score")
