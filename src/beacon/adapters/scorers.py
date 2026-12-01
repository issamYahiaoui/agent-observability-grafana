"""Scorers for agent runs.

`TrailScorer` hands the C1 trajectory to agent-trajectory-evals when that package is installed
(an optional, off-by-default integration). `RuleScorer` is the deterministic fake used by
default and in tests: it scores what can be read off the trace alone.
"""

import importlib
from collections.abc import Callable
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
