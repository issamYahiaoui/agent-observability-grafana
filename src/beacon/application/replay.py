"""Use case: score finished agent runs from the trace store and write the scores back."""

from collections.abc import Callable
from dataclasses import dataclass

from beacon.application.ports import Scorer, TelemetrySink, TraceSource
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.trajectory import trajectory_from_spans


@dataclass(frozen=True, slots=True)
class ReplaySummary:
    runs_found: int
    runs_scored: int
    evaluations: int


class ReplayEvaluations:
    def __init__(
        self, source: TraceSource, scorer: Scorer, sink: TelemetrySink, commit: str, clock: Callable[[], int]
    ) -> None:
        self._source = source
        self._scorer = scorer
        self._sink = sink
        self._commit = commit
        self._clock = clock

    def run(self, since_s: int = 3600, limit: int = 50) -> ReplaySummary:
        traces = self._source.agent_runs(since_s, limit)
        results: list[EvaluationResult] = []
        scored = 0
        for spans in traces:
            trajectory = trajectory_from_spans(spans)
            if trajectory is None:
                continue
            scored += 1
            now = self._clock()
            results.extend(
                EvaluationResult(
                    name=s.name,
                    score=s.value,
                    trace_id=trajectory.run_id,
                    span_id=trajectory.root_span_id,
                    commit=self._commit,
                    time_ns=now,
                    label=s.label,
                    explanation=s.explanation,
                )
                for s in self._scorer.score(trajectory)
            )
        if results:
            self._sink.send_evaluations(results, {"service.name": "beacon-replay"})
        return ReplaySummary(len(traces), scored, len(results))
