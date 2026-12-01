"""Ports: what the use cases need from the outside world."""

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from beacon.domain.evaluation import EvaluationResult
from beacon.domain.fixtures import Fixture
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
