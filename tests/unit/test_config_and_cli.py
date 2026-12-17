import pytest

from beacon import cli
from beacon.adapters.scorers import RuleScorer, TrailScorer, TrajassertScorer
from beacon.cli import build_parser
from beacon.config import Settings


def test_settings_read_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEACON_OTLP_ENDPOINT", "http://collector:4318")
    monkeypatch.setenv("BEACON_SAMPLE_RUNS_PER_FIXTURE", "3")
    settings = Settings()
    assert str(settings.otlp_endpoint) == "http://collector:4318/"
    assert settings.sample_runs_per_fixture == 3


def test_settings_reject_invalid_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEACON_SAMPLE_INTERVAL_S", "-1")
    with pytest.raises(ValueError, match="greater than 0"):
        Settings()


@pytest.mark.parametrize(
    "argv",
    [
        ["conformance", "--update"],
        ["sample-data", "--once"],
        ["replay", "--since", "60"],
        ["bench", "--runs", "30"],
    ],
)
def test_every_command_parses(argv: list[str]) -> None:
    assert build_parser().parse_args(argv).command == argv[0]


def test_auto_falls_back_to_the_rule_scorer_without_trajassert(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "trajassert_installed", lambda: False)
    name, scorer = cli.select_scorer(Settings())
    assert (name, type(scorer)) == ("rule", RuleScorer)


@pytest.mark.parametrize(("spec", "expected"), [("rule", RuleScorer), ("trail", TrajassertScorer)])
def test_scorer_can_be_named(monkeypatch: pytest.MonkeyPatch, spec: str, expected: type) -> None:
    monkeypatch.setenv("BEACON_SCORER", spec)
    assert type(cli.select_scorer(Settings())[1]) is expected


def test_a_module_function_entry_point_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEACON_SCORER", "json:loads")
    name, scorer = cli.select_scorer(Settings())
    assert (name, type(scorer)) == ("json:loads", TrailScorer)


def test_trail_budgets_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEACON_TRAIL_MAX_STEPS", "8")
    monkeypatch.setenv("BEACON_TRAIL_COST_UNDER_USD", "0.05")
    settings = Settings()
    assert (settings.trail_max_steps, settings.trail_cost_under_usd) == (8, 0.05)


@pytest.mark.parametrize("spec", ["trajassert", "a b:c", "rule;rm"])
def test_an_unknown_scorer_is_rejected(monkeypatch: pytest.MonkeyPatch, spec: str) -> None:
    monkeypatch.setenv("BEACON_SCORER", spec)
    with pytest.raises(ValueError, match="scorer"):
        Settings()


def test_empty_budgets_leave_the_check_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """`.env.example` lists every budget empty; an empty value means the check does not run."""
    monkeypatch.setenv("BEACON_TRAIL_COST_UNDER_USD", "")
    monkeypatch.setenv("BEACON_TRAIL_STEP_MS_UNDER", "")
    settings = Settings()
    assert (settings.trail_cost_under_usd, settings.trail_step_ms_under) == (None, None)
