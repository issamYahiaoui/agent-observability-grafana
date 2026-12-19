"""Ports: what the use cases need from the outside world."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from beacon.domain.content import ContentLine
from beacon.domain.content_log import LogLine
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.fixtures import Fixture
from beacon.domain.scoring import Answer, JudgeTask
from beacon.domain.spans import Attributes, Span
from beacon.domain.trajectory import Score, Trajectory


class Normaliser(Protocol):
    """Runs raw OTLP/JSON traces through the normalisation rules and returns what comes out."""

    def normalise(self, payload: Mapping[str, Any]) -> list[Span]: ...


class FixtureRepository(Protocol):
    def all(self) -> list[Fixture]: ...

    def save_expected(self, name: str, expected: list[dict[str, Any]]) -> None: ...

    def traces(self) -> dict[str, list[Span]]:
        """Each fixture's recorded spans by fixture name, as recorded (before normalisation)."""
        ...


class TelemetrySink(Protocol):
    def send_traces(self, spans: Sequence[Span]) -> None: ...

    def send_evaluations(self, results: Sequence[EvaluationResult], resource: Attributes) -> None: ...


class TraceSource(Protocol):
    """Finds finished agent runs in a trace store."""

    def agent_runs(self, since_s: int, limit: int) -> list[list[Span]]: ...


class Scorer(Protocol):
    """Scores one agent run. The real adapter is agent-trajectory-evals; tests use a rule scorer."""

    def score(self, trajectory: Trajectory) -> list[Score]: ...


class LogStoreError(RuntimeError):
    """The log store could not take the lines. `retry` says whether sending them again can help."""

    def __init__(self, message: str, *, retry: bool) -> None:
        super().__init__(message)
        self.retry = retry


class LogStore(Protocol):
    """Keeps log lines under one service name each. Raises LogStoreError."""

    def write(self, service_name: str, lines: Sequence[LogLine]) -> None: ...


class ContentSource(Protocol):
    """Reads back the captured messages of one trace. Raises LogStoreError."""

    def messages(self, trace_id: str, start_ns: int, end_ns: int) -> list[ContentLine]: ...


class SpendLog(LogStore, Protocol):
    """A log store that can add up what was booked in it. Raises LogStoreError."""

    def tokens_since(self, service_name: str, start_ns: int, now_ns: int) -> int: ...


class JudgeError(RuntimeError):
    """The judge gave no usable answer. `tokens` is what that cost, None when it is not known."""

    def __init__(self, message: str, *, tokens: int | None) -> None:
        super().__init__(message)
        self.tokens = tokens


@dataclass(frozen=True, slots=True)
class Verdict:
    """One answer for each question. `tokens` is None when the endpoint does not count them."""

    answers: tuple[Answer, ...]
    tokens: int | None


class Judge(Protocol):
    """Answers yes/no questions about a run. Raises JudgeError."""

    @property
    def model(self) -> str: ...

    def most_tokens(self, task: JudgeTask) -> int:
        """The most this call can use, for the budget."""
        ...

    def ask(self, task: JudgeTask) -> Verdict: ...
