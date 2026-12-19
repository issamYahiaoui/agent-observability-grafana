import importlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.otlp_json import encode_traces, parse_traces
from beacon.domain.conformance import check_spans
from beacon.domain.fixtures import apply_snapshot
from beacon.domain.panels import overview
from beacon.playground import MAX_INPUT_BYTES, inspect
from tests.factories import agent, chat, tool


def run(text: str) -> dict[str, Any]:
    return json.loads(inspect(text))


def normalised(fixtures: FixtureDirectory, name: str) -> list[Any]:
    fixture = next(f for f in fixtures.all() if f.name == name)
    assert fixture.expected is not None
    return apply_snapshot(parse_traces(fixture.payload), fixture.expected)


def test_every_recorded_run_with_its_golden_output_conforms(fixtures: FixtureDirectory) -> None:
    for fixture in fixtures.all():
        spans = normalised(fixtures, fixture.name)
        report = check_spans(fixture.name, spans, fixture.meta.operations)
        assert report.passed, (fixture.name, report.violations, report.missing_operations)


def test_snapshot_must_cover_every_input_span(fixtures: FixtureDirectory) -> None:
    fixture = next(iter(fixtures.all()))
    with pytest.raises(ValueError, match="snapshot entries"):
        apply_snapshot(parse_traces(fixture.payload), (fixture.expected or [])[1:])


def test_a_normalised_run_passes_and_gives_panel_figures(fixtures: FixtureDirectory) -> None:
    report = run(json.dumps(encode_traces(normalised(fixtures, "pydantic-ai"))))
    assert report["ok"]
    assert report["passed"]
    assert report["violations"] == []
    assert report["conventions"].endswith("v0.1.0")
    assert report["overview"]["agent_runs"] == 1
    assert report["overview"]["tool_calls"] == 1
    assert report["overview"]["tokens"] > 0
    assert report["trajectory"]["harness"] == "pydantic-ai"
    assert report["spans"][0]["operation"] == "invoke_agent"


def test_the_rules_run_on_pasted_spans() -> None:
    def calls(*arguments: str) -> str:
        found = [
            tool(extra={"gen_ai.tool.call.arguments": a}).with_changes(span_id=f"{i:016x}")
            for i, a in enumerate(arguments)
        ]
        return json.dumps(encode_traces([agent(), *found, chat().with_changes(start_ns=5, end_ns=9)]))

    (problem,) = run(calls("{}", "{}", "{}"))["problems"]
    assert problem["title"] == "search called 3 times with the same arguments"
    assert problem["span"] == "execute_tool search"
    assert run(calls("{}", "{}", "[]"))["problems"] == []
    assert run(json.dumps(encode_traces([chat()])))["problems"] is None


def test_raw_sdk_output_fails_with_named_rules(fixtures: FixtureDirectory) -> None:
    fixture = next(f for f in fixtures.all() if f.name == "openai-agents")
    report = run(json.dumps(fixture.payload))
    assert report["ok"]
    assert not report["passed"]
    assert {v["rule"] for v in report["violations"]} >= {"foreign-attribute"}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "empty"),
        ("{", "Not valid JSON"),
        ("[]", "resourceSpans"),
        ('{"resourceSpans": []}', "no spans"),
        ('{"resourceSpans": [{"scopeSpans": [{"spans": [{"name": 1}]}]}]}', "traceId: Field required"),
        (" " * (MAX_INPUT_BYTES + 1), "over 1000 kB"),
    ],
)
def test_bad_input_gives_a_readable_error(text: str, message: str) -> None:
    report = run(text)
    assert not report["ok"]
    assert message in report["error"]


def test_overview_counts_runs_tokens_cost_and_tool_errors() -> None:
    failed = tool().with_changes(attributes={**tool().attributes, "error.type": "timeout"})
    priced = chat(
        extra={
            "gen_ai.usage.input_tokens": 100,
            "gen_ai.usage.output_tokens": 20,
            "gen_ai.usage.cache_read.input_tokens": 40,
            "beacon.cost.usd": 0.5,
            "gen_ai.response.time_to_first_chunk": 0.2,
        }
    )
    figures = overview([agent(), priced, tool(), failed])
    assert figures.agent_runs == 1
    assert figures.tokens == 120
    assert figures.cache_hit_share == 0.4
    assert figures.cost_usd == 0.5
    assert figures.tool_error_rate == 0.5
    assert figures.time_to_first_chunk_s == 0.2


def test_overview_of_no_agent_spans_is_empty() -> None:
    figures = overview([])
    assert (figures.agent_runs, figures.tool_error_rate, figures.cache_hit_share, figures.cost_usd) == (
        0,
        None,
        None,
        None,
    )


def test_the_site_bundle_holds_every_module_the_entry_point_imports(tmp_path: Path) -> None:
    """Import it from a copy of the bundle alone, as the browser does."""
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    try:
        sources = importlib.import_module("playground").SOURCES
    finally:
        sys.path.remove(str(root / "scripts"))
    for name in sources:
        target = tmp_path / "beacon" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((root / "src" / "beacon" / name).read_bytes())
    code = f"import sys; sys.path.insert(0, {str(tmp_path)!r}); import beacon.playground"
    subprocess.run([sys.executable, "-c", code], check=True, cwd=tmp_path)


def test_failed_claude_tool_counts_on_its_execute_tool_span(fixtures: FixtureDirectory) -> None:
    figures = overview(normalised(fixtures, "claude-agent-sdk-tool-error"))
    assert (figures.tool_calls, figures.tool_errors) == (1, 1)
    assert overview(normalised(fixtures, "claude-agent-sdk")).tool_errors == 0
