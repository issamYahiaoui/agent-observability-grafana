"""Use case: keep the demo dashboards populated by replaying recorded fixtures as live traffic."""

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from beacon.application.ports import FixtureRepository, TelemetrySink
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.sample import conversation_id, edit_text, jitter_tokens, loop_tool, replay_trace
from beacon.domain.spans import Span

#: Demo commits that evaluation scores are attributed to, oldest first, with their mean quality.
DEMO_COMMITS: tuple[tuple[str, float], ...] = (
    ("3f9c2a1", 0.71),
    ("8b04d6e", 0.78),
    ("c51e7f0", 0.74),
    ("e2a9b33", 0.86),
)
#: Share of runs that continue the previous conversation, for SDKs that send a conversation id.
CONTINUE_RATE = 0.4
#: How often a run that gets stuck makes the same call.
LOOP_LENGTH = 5
#: Half the runs of this fixture use an edited system prompt, so one agent shows up in two versions.
EDITED_FIXTURE = "pydantic-ai"
EDITED_PROMPT = ("Answer weather questions.", "Answer weather questions. Be brief.")
EVALUATIONS = ("task_success", "tool_selection")


@dataclass(frozen=True, slots=True)
class TickResult:
    traces: int
    spans: int
    evaluations: int


def _target_speed(spans: Sequence[Span], rng: random.Random) -> float:
    """Fixtures recorded against fake models run in milliseconds; stretch them to plausible seconds."""
    duration_s = (max(s.end_ns for s in spans) - min(s.start_ns for s in spans)) / 1e9
    if duration_s >= 1.0:
        return rng.uniform(0.8, 1.6)
    return rng.uniform(1.5, 9.0) / max(duration_s, 1e-3)


class GenerateSampleData:
    def __init__(
        self,
        fixtures: FixtureRepository,
        sink: TelemetrySink,
        clock: Callable[[], int],
        rng: random.Random,
        tool_failure_rate: float = 0.08,
        loop_rate: float = 0.04,
    ) -> None:
        self._traces = fixtures.traces()
        self._sink = sink
        self._clock = clock
        self._rng = rng
        self._tool_failure_rate = tool_failure_rate
        self._loop_rate = loop_rate
        self._ticks = 0
        self._last_conversation: dict[str, str] = {}

    def _conversation(self, name: str) -> str | None:
        """Now and then a run is the next turn of the one before it."""
        return self._last_conversation.get(name) if self._rng.random() < CONTINUE_RATE else None

    def _commit(self) -> tuple[str, float]:
        return DEMO_COMMITS[(self._ticks // 20) % len(DEMO_COMMITS)]

    def tick(self, runs_per_fixture: int = 1) -> TickResult:
        """Send one batch: each fixture replayed `runs_per_fixture` times, plus evaluation scores."""
        now = self._clock()
        batch: list[Span] = []
        evaluations: list[EvaluationResult] = []
        commit, quality = self._commit()
        for name, recorded in self._traces.items():
            for _ in range(runs_per_fixture):
                start = now - self._rng.randint(5, 25) * 1_000_000_000
                fail = self._rng.random() < self._tool_failure_rate
                source = (
                    loop_tool(recorded, LOOP_LENGTH) if self._rng.random() < self._loop_rate else recorded
                )
                if name == EDITED_FIXTURE and self._rng.random() < 0.5:
                    source = edit_text(source, *EDITED_PROMPT)
                run = replay_trace(
                    source,
                    start_ns=start,
                    rng=self._rng,
                    speed=_target_speed(recorded, self._rng),
                    fail_tools=fail,
                    service_name=f"{name}-demo",
                    conversation=self._conversation(name),
                )
                self._last_conversation[name] = conversation_id(run)
                run = jitter_tokens(run, self._rng)
                batch.extend(run)
                evaluations.extend(self._score(run, commit, quality - (0.25 if fail else 0.0), now))
        self._sink.send_traces(batch)
        self._sink.send_evaluations(evaluations, {"service.name": "beacon-sample-evals"})
        self._ticks += 1
        return TickResult(len(self._traces) * runs_per_fixture, len(batch), len(evaluations))

    def _score(self, run: Sequence[Span], commit: str, quality: float, now: int) -> list[EvaluationResult]:
        roots = [s for s in run if not s.parent_span_id]
        if not roots:
            return []
        root = roots[0]
        results: list[EvaluationResult] = []
        for name in EVALUATIONS:
            score = min(1.0, max(0.0, self._rng.gauss(quality, 0.08)))
            results.append(
                EvaluationResult(
                    name=name,
                    score=round(score, 3),
                    trace_id=root.trace_id,
                    span_id=root.span_id,
                    commit=commit,
                    time_ns=now,
                    label="pass" if score >= 0.7 else "fail",
                )
            )
        return results
