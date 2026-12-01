"""Use case: run every recorded fixture through the normaliser and check what comes out."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from beacon.application.ports import FixtureRepository, Normaliser
from beacon.domain.conformance import ConformanceReport, check_spans
from beacon.domain.fixtures import Fixture, snapshot


@dataclass(frozen=True, slots=True)
class ConformanceOutcome:
    fixture: Fixture
    report: ConformanceReport
    actual: list[dict[str, Any]]

    @property
    def matches_golden(self) -> bool:
        return self.fixture.expected == self.actual

    @property
    def passed(self) -> bool:
        return self.report.passed and self.matches_golden


def _input_order(payload: dict[str, Any]) -> list[str]:
    return [
        str(span["spanId"]).lower()
        for rs in payload.get("resourceSpans", [])
        for ss in rs.get("scopeSpans", [])
        for span in ss.get("spans", [])
    ]


class RunConformance:
    def __init__(self, normaliser: Normaliser, fixtures: FixtureRepository) -> None:
        self._normaliser = normaliser
        self._fixtures = fixtures

    def check(self, fixture: Fixture) -> ConformanceOutcome:
        spans = self._normaliser.normalise(fixture.payload)
        report = check_spans(fixture.name, spans, fixture.meta.operations)
        return ConformanceOutcome(fixture, report, snapshot(spans, _input_order(fixture.payload)))

    def run(
        self, *, update: bool = False, on_result: Callable[[ConformanceOutcome], None] | None = None
    ) -> list[ConformanceOutcome]:
        outcomes: list[ConformanceOutcome] = []
        for fixture in self._fixtures.all():
            outcome = self.check(fixture)
            if update and outcome.report.passed:
                self._fixtures.save_expected(fixture.name, outcome.actual)
                outcome = self.check(self._reload(fixture.name))
            outcomes.append(outcome)
            if on_result:
                on_result(outcome)
        return outcomes

    def _reload(self, name: str) -> Fixture:
        return next(f for f in self._fixtures.all() if f.name == name)
