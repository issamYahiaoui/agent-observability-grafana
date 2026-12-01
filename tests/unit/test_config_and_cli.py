import pytest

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
