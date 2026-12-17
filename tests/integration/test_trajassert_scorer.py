"""The trajassert scorer against the real package, installed from its tagged release (dev group)."""

import pytest

from beacon.adapters.scorers import TrailChecks, TrajassertScorer, trajassert_installed
from beacon.cli import select_scorer
from beacon.config import Settings
from beacon.domain.spans import StatusCode
from beacon.domain.trajectory import trajectory_from_spans
from tests.factories import agent, chat, tool


def test_trajassert_is_installed_for_the_test_suite() -> None:
    """CI installs the dev group, so this integration must not silently fall back to the rule scorer."""
    assert trajassert_installed()


def test_auto_picks_trajassert_when_it_is_installed() -> None:
    name, scorer = select_scorer(Settings())
    assert name == "trajassert"
    assert isinstance(scorer, TrajassertScorer)


def test_a_run_within_budget_passes_every_check() -> None:
    priced = chat(extra={"beacon.cost.usd": 0.0012})
    trajectory = trajectory_from_spans([agent(), priced, tool()])
    assert trajectory is not None
    checks = TrailChecks(
        max_steps=5, cost_under_usd=0.01, input_tokens_under=100, output_tokens_under=100, step_ms_under=5000
    )
    scores = {s.name: s for s in TrajassertScorer(checks).score(trajectory)}
    assert set(scores) == {
        "trail.max_steps",
        "trail.cost_under",
        "trail.tokens_under",
        "trail.step_duration_under",
        "trail.score",
    }
    assert all(s.label == "pass" for s in scores.values())
    assert scores["trail.score"].value == 1.0
    assert scores["trail.cost_under"].explanation == "the run cost $0.0012, under $0.0100"


def test_a_run_over_budget_names_what_failed() -> None:
    slow = tool().with_changes(end_ns=3_000_000_000, status=StatusCode.ERROR)
    trajectory = trajectory_from_spans([agent(), chat(extra={"beacon.cost.usd": 0.5}), slow])
    assert trajectory is not None
    scores = {
        s.name: s
        for s in TrajassertScorer(TrailChecks(max_steps=1, cost_under_usd=0.1, step_ms_under=1000)).score(
            trajectory
        )
    }
    assert (scores["trail.max_steps"].value, scores["trail.cost_under"].value) == (1.0, 0.0)
    assert scores["trail.step_duration_under"].label == "fail"
    assert "3000 ms" in (scores["trail.step_duration_under"].explanation or "")
    assert (scores["trail.score"].value, scores["trail.score"].explanation) == (
        0.333,
        "1 of 3 trajassert checks passed",
    )


def test_a_run_without_tool_calls_skips_the_latency_check() -> None:
    trajectory = trajectory_from_spans([agent(), chat()])
    assert trajectory is not None
    names = [s.name for s in TrajassertScorer(TrailChecks(step_ms_under=10)).score(trajectory)]
    assert names == ["trail.max_steps", "trail.score"]


@pytest.mark.parametrize("name", ["", "helper"])
def test_trajectories_beacon_builds_are_valid_c1_for_trajassert(name: str) -> None:
    import trajassert  # noqa: PLC0415  (the import is what is under test)

    root = agent(name) if name else agent().with_changes(attributes={"gen_ai.operation.name": "invoke_agent"})
    trajectory = trajectory_from_spans([root, chat(), tool()])
    assert trajectory is not None
    loaded = trajassert.load_c1(trajectory.to_c1())
    assert loaded.task_id == (name or "invoke_agent helper")
