import random
from collections.abc import Sequence
from pathlib import Path

from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.scorers import RuleScorer
from beacon.application.replay import ReplayEvaluations
from beacon.application.sample_data import DEMO_COMMITS, GenerateSampleData
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.spans import Attributes, Span
from tests.factories import agent, chat, tool

ROOT = Path(__file__).resolve().parents[2]


class RecordingSink:
    def __init__(self) -> None:
        self.spans: list[Span] = []
        self.evaluations: list[EvaluationResult] = []

    def send_traces(self, spans: Sequence[Span]) -> None:
        self.spans.extend(spans)

    def send_evaluations(self, results: Sequence[EvaluationResult], resource: Attributes) -> None:
        self.evaluations.extend(results)


class FakeSource:
    def __init__(self, runs: list[list[Span]]) -> None:
        self.runs = runs

    def agent_runs(self, since_s: int, limit: int) -> list[list[Span]]:
        return self.runs[:limit]


def test_sample_data_replays_every_fixture_with_evaluations() -> None:
    fixtures = FixtureDirectory(ROOT / "fixtures")
    sink = RecordingSink()
    now = 1_800_000_000_000_000_000
    result = GenerateSampleData(fixtures, sink, lambda: now, random.Random(7)).tick(runs_per_fixture=2)
    recorded = sum(len(t) for t in fixtures.traces().values())
    assert result.traces == 2 * len(fixtures.all())
    assert result.spans == len(sink.spans) == 2 * recorded
    assert all(now - 30_000_000_000 <= s.start_ns <= now for s in sink.spans if not s.parent_span_id)
    assert {e.commit for e in sink.evaluations} == {DEMO_COMMITS[0][0]}
    assert all(0.0 <= e.score <= 1.0 for e in sink.evaluations)
    assert len(sink.evaluations) == 2 * result.traces
    assert {str(s.resource["service.name"]) for s in sink.spans} == {f"{f.name}-demo" for f in fixtures.all()}


def test_sample_data_stretches_millisecond_fixtures_to_seconds() -> None:
    sink = RecordingSink()
    GenerateSampleData(FixtureDirectory(ROOT / "fixtures"), sink, lambda: 10**19, random.Random(1)).tick()
    roots = [s for s in sink.spans if not s.parent_span_id]
    assert min(s.duration_s for s in roots) >= 1.0


def test_replay_scores_agent_runs_and_attributes_the_commit() -> None:
    run = [agent(), chat(), tool()]
    sink = RecordingSink()
    summary = ReplayEvaluations(FakeSource([run, [chat()]]), RuleScorer(), sink, "abc1234", lambda: 99).run()
    assert (summary.runs_found, summary.runs_scored, summary.evaluations) == (2, 1, 2)
    assert {(e.name, e.score, e.commit, e.span_id) for e in sink.evaluations} == {
        ("task_completed", 1.0, "abc1234", "r" * 16),
        ("tool_success_rate", 1.0, "abc1234", "r" * 16),
    }


def test_replay_with_no_runs_sends_nothing() -> None:
    sink = RecordingSink()
    assert ReplayEvaluations(FakeSource([]), RuleScorer(), sink, "x", lambda: 0).run().evaluations == 0
    assert sink.evaluations == []
