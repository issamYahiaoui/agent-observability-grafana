"""Scorers for agent runs.

`TrajassertScorer` runs the checks of `trajassert` (agent-trajectory-evals) on the C1
trajectory; `beacon replay` picks it by default when that package is installed. `TrailScorer`
calls any other `module:function` entry point. `RuleScorer` is the deterministic fallback when
neither is available, and the scorer the unit tests use: it scores what can be read off the
trace alone.
"""

import importlib
import importlib.util
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from beacon.domain.trajectory import Score, Trajectory


class RuleScorer:
    """Two trace-only checks: did the run finish, and did its tool calls succeed."""

    def __init__(self, max_steps: int = 20) -> None:
        self._max_steps = max_steps

    def score(self, trajectory: Trajectory) -> list[Score]:
        completed = trajectory.stop_reason == "completed" and len(trajectory.steps) <= self._max_steps
        failed = sum(1 for s in trajectory.steps if s.error)
        tool_success = 1.0 if not trajectory.steps else 1 - failed / len(trajectory.steps)
        return [
            Score(
                "task_completed",
                1.0 if completed else 0.0,
                "pass" if completed else "fail",
                f"stop_reason={trajectory.stop_reason}, steps={len(trajectory.steps)}",
            ),
            Score(
                "tool_success_rate",
                round(tool_success, 3),
                "pass" if failed == 0 else "fail",
                f"{failed} of {len(trajectory.steps)} tool calls failed",
            ),
        ]


class TrailUnavailableError(RuntimeError):
    pass


class TrailScorer:
    """Calls a scoring function `module:function(c1_dict) -> list[dict(name, score, label?, explanation?)]`.

    The entry point is configurable because agent-trajectory-evals is a sibling repository whose
    Python API is owned there; Beacon depends only on the C1 trajectory contract.
    """

    def __init__(self, entry_point: str) -> None:
        module_name, _, attr = entry_point.partition(":")
        try:
            module = importlib.import_module(module_name)
        except ImportError as exc:
            raise TrailUnavailableError(f"cannot import {module_name!r}: {exc}") from exc
        self._fn: Callable[[dict[str, Any]], list[dict[str, Any]]] = getattr(module, attr)

    def score(self, trajectory: Trajectory) -> list[Score]:
        return [
            Score(str(r["name"]), float(r["score"]), r.get("label"), r.get("explanation"))
            for r in self._fn(trajectory.to_c1())
        ]


TRAJASSERT = "trajassert"


def trajassert_installed() -> bool:
    return importlib.util.find_spec(TRAJASSERT) is not None


@dataclass(frozen=True, slots=True)
class TrailChecks:
    """Which trajassert checks run on every replayed agent run. `None` leaves a check out."""

    max_steps: int = 20
    cost_under_usd: float | None = None
    input_tokens_under: int | None = None
    output_tokens_under: int | None = None
    step_ms_under: float | None = None


class TrajassertScorer:
    """Scores a run with trajassert: one 1/0 score per check, plus `trail.score`, the share passed.

    Only checks that need no knowledge of the task run here (step, cost, token and latency
    budgets); assertions about which tools a task should call belong in that task's tests.
    """

    def __init__(self, checks: TrailChecks | None = None) -> None:
        try:
            self._trail = importlib.import_module(TRAJASSERT)
        except ImportError as exc:
            raise TrailUnavailableError(f"cannot import {TRAJASSERT!r}: {exc}") from exc
        self._checks = checks or TrailChecks()

    def score(self, trajectory: Trajectory) -> list[Score]:
        run = self._trail.TrajectoryAssertions(self._trail.load_c1(trajectory.to_c1()), soft=True)
        c = self._checks
        run.max_steps(c.max_steps)
        if c.cost_under_usd is not None:
            run.cost_under(c.cost_under_usd)
        if c.input_tokens_under is not None or c.output_tokens_under is not None:
            run.tokens_under(input=c.input_tokens_under, output=c.output_tokens_under)
        if c.step_ms_under is not None and trajectory.steps:
            run.step_duration_under(c.step_ms_under)
        scores = [
            Score(
                f"trail.{r.name.partition('(')[0]}",
                1.0 if r.passed else 0.0,
                "pass" if r.passed else "fail",
                r.message,
            )
            for r in run.results
        ]
        passed = sum(1 for s in scores if s.value == 1.0)
        summary = f"{passed} of {len(scores)} trajassert checks passed"
        share = round(passed / len(scores), 3)
        return [*scores, Score("trail.score", share, "pass" if passed == len(scores) else "fail", summary)]
