"""The conventions drift check: which used names changed, how it is reported, and the CLI around it."""

from pathlib import Path
from textwrap import dedent

import pytest

from beacon.adapters.semconv_registry import RegistryError, load_registry
from beacon.cli import drift_texts, main
from beacon.domain.drift import (
    Change,
    Deprecation,
    Drift,
    DriftReport,
    Kind,
    Registry,
    compare,
    render_markdown,
    render_text,
    used_names,
)

PINNED = Registry(
    attributes={
        "gen_ai.request.model": None,
        "gen_ai.usage.input_tokens": None,
        "gen_ai.tool.name": None,
        "gen_ai.agent.name": None,
        "gen_ai.unused.thing": None,
        "gen_ai.old.name": Deprecation("renamed", "gen_ai.older.name"),
    },
    metrics={"gen_ai.client.operation.duration": None, "gen_ai.execute_tool.duration": None},
    events={"gen_ai.evaluation.result": None},
    operations={"chat": None, "execute_tool": None, "retrieval": None},
)

LATEST = Registry(
    attributes={
        "gen_ai.request.model": None,
        "gen_ai.usage.input_tokens": Deprecation("renamed", "gen_ai.usage.input.tokens"),
        "gen_ai.agent.name": Deprecation("obsoleted", note="use gen_ai.agent.id"),
        "gen_ai.old.name": Deprecation("renamed", "gen_ai.older.name"),
        "gen_ai.brand.new": None,
    },
    metrics={"gen_ai.client.operation.duration": None, "gen_ai.execute_tool.duration": None},
    events={"gen_ai.evaluation.result": None},
    operations={"chat": None, "execute_tool": None, "retrieval": Deprecation("obsoleted")},
)

RULES = """
- set(attributes["gen_ai.request.model"], attributes["llm.model_name"])
- set(attributes["gen_ai.usage.input_tokens"], attributes["llm.token_count.prompt"])
- set(attributes["gen_ai.old.name"], "x")
"""
DASHBOARD = "sum by (gen_ai_agent_name) (rate(gen_ai_execute_tool_duration_seconds_count[5m]))"


def _report() -> DriftReport:
    used = used_names([RULES, DASHBOARD, "gen_ai.evaluation.result", "gen_ai.tool.names_x"], PINNED)
    return compare(
        used, ["chat", "retrieval", "beacon_only"], PINNED, LATEST, pinned_ref="v0.1.0", latest_ref="main"
    )


def test_used_names_reads_dotted_and_promql_forms_of_pinned_names_only() -> None:
    used = used_names([RULES, DASHBOARD], PINNED)
    assert used[Kind.ATTRIBUTE] == {
        "gen_ai.request.model",
        "gen_ai.usage.input_tokens",
        "gen_ai.old.name",
        "gen_ai.agent.name",  # as the PromQL label gen_ai_agent_name
    }
    assert used[Kind.METRIC] == {"gen_ai.execute_tool.duration"}  # with the _seconds_count suffix
    assert used[Kind.EVENT] == frozenset()


def test_promql_form_needs_a_name_boundary() -> None:
    used = used_names(["my_gen_ai_request_model_total", "gen_ai.tool.names_x"], PINNED)
    assert used[Kind.ATTRIBUTE] == frozenset()


def test_compare_reports_renamed_deprecated_and_removed_names() -> None:
    report = _report()
    assert report.drifts == (
        Drift(Kind.ATTRIBUTE, "gen_ai.agent.name", Change.DEPRECATED, "obsoleted: use gen_ai.agent.id"),
        Drift(
            Kind.ATTRIBUTE,
            "gen_ai.usage.input_tokens",
            Change.RENAMED,
            "renamed to gen_ai.usage.input.tokens",
        ),
        Drift(Kind.OPERATION, "retrieval", Change.DEPRECATED, "obsoleted"),
    )


def test_a_used_name_missing_from_latest_is_removed() -> None:
    used = used_names(['attributes["gen_ai.tool.name"]'], PINNED)
    report = compare(used, [], PINNED, LATEST, pinned_ref="v0.1.0", latest_ref="main")
    assert report.drifts == (Drift(Kind.ATTRIBUTE, "gen_ai.tool.name", Change.REMOVED, "no longer defined"),)


def test_names_already_deprecated_when_pinned_and_unknown_operations_are_not_drift() -> None:
    report = _report()
    names = {d.name for d in report.drifts}
    assert "gen_ai.old.name" not in names
    assert report.checked[Kind.OPERATION] == {"chat", "retrieval"}


def test_no_drift_when_nothing_changed() -> None:
    report = compare(used_names([RULES], PINNED), ["chat"], PINNED, PINNED, pinned_ref="a", latest_ref="a")
    assert not report.has_drift
    assert report.added == ()
    assert "no renamed, deprecated or removed names" in render_text(report)
    assert "No renamed, deprecated or removed names." in render_markdown(report)


def test_new_names_are_listed_but_are_not_drift() -> None:
    report = _report()
    assert report.added == ("gen_ai.brand.new",)


def test_reports_name_each_change() -> None:
    report = _report()
    text = render_text(report)
    assert "pinned v0.1.0 against main" in text
    assert "renamed    attribute gen_ai.usage.input_tokens: renamed to gen_ai.usage.input.tokens" in text
    markdown = render_markdown(report)
    assert "| renamed | attribute | `gen_ai.usage.input_tokens` | renamed to gen_ai.usage.input.tokens |" in (
        markdown
    )


def test_markdown_escapes_pipes_in_details() -> None:
    latest = Registry(
        attributes={"gen_ai.request.model": Deprecation("obsoleted", note="a | b")}, operations={"chat": None}
    )
    pinned = Registry(attributes={"gen_ai.request.model": None}, operations={"chat": None})
    report = compare(used_names([RULES], pinned), [], pinned, latest, pinned_ref="p", latest_ref="l")
    assert r"obsoleted: a \| b" in render_markdown(report)


def test_repo_sources_mention_the_core_names() -> None:
    corpus = "\n".join(drift_texts())
    for name in (
        "gen_ai.operation.name",
        "gen_ai_client_operation_duration_seconds",
        "gen_ai.evaluation.result",
    ):
        assert name in corpus


# --- the registry reader and the command --------------------------------------------------------

PINNED_YAML = """
file_format: definition/2
attributes:
  - key: gen_ai.operation.name
    type:
      members:
        - id: chat
          value: "chat"
        - id: retrieval
          value: "retrieval"
  - key: gen_ai.request.model
    type: string
  - key: gen_ai.usage.input_tokens
    type: int
"""

LATEST_YAML = """
file_format: definition/2
attributes:
  - key: gen_ai.operation.name
    type:
      members:
        - id: chat
          value: "chat"
        - id: retrieval
          value: "retrieval"
          deprecated:
            reason: obsoleted
            note: >
              Use the database
              conventions.
  - key: gen_ai.request.model
    type: string
  - key: gen_ai.usage.input_tokens
    type: int
    deprecated:
      reason: renamed
      renamed_to: gen_ai.usage.input.tokens
"""

METRICS_YAML = """
file_format: definition/2
metrics:
  - name: gen_ai.client.operation.duration
    instrument: histogram
    future_field: ignored
events:
  - name: gen_ai.evaluation.result
"""


def _model(root: Path, registry: str) -> Path:
    model = root / "model"
    (model / "gen-ai").mkdir(parents=True)
    (model / "gen-ai" / "registry.yaml").write_text(dedent(registry))
    (model / "gen-ai" / "metrics.yaml").write_text(dedent(METRICS_YAML))
    (model / "manifest.yaml").write_text("name: test\n")
    return model


def test_load_registry_reads_attributes_enum_metrics_events_and_deprecations(tmp_path: Path) -> None:
    registry = load_registry(_model(tmp_path, LATEST_YAML))
    assert registry.attributes["gen_ai.request.model"] is None
    assert registry.attributes["gen_ai.usage.input_tokens"] == Deprecation(
        "renamed", "gen_ai.usage.input.tokens"
    )
    assert registry.operations["retrieval"] == Deprecation("obsoleted", None, "Use the database conventions.")
    assert set(registry.metrics) == {"gen_ai.client.operation.duration"}
    assert set(registry.events) == {"gen_ai.evaluation.result"}


def test_load_registry_rejects_a_directory_without_the_registry(tmp_path: Path) -> None:
    with pytest.raises(RegistryError, match="no YAML"):
        load_registry(tmp_path)
    (tmp_path / "x.yaml").write_text("file_format: definition/2\n")
    with pytest.raises(RegistryError, match=r"gen_ai\.operation\.name"):
        load_registry(tmp_path)


def test_drift_command_prints_and_appends_a_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pinned = _model(tmp_path / "pinned", PINNED_YAML)
    latest = _model(tmp_path / "latest", LATEST_YAML)
    summary = tmp_path / "summary.md"
    summary.write_text("earlier step\n")
    args = ["drift", "--pinned-model", str(pinned), "--model", str(latest), "--summary", str(summary)]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "renamed    attribute gen_ai.usage.input_tokens: renamed to gen_ai.usage.input.tokens" in out
    assert "deprecated operation retrieval: obsoleted: Use the database conventions." in out
    assert summary.read_text().startswith("earlier step\n## GenAI conventions drift: v0.1.0 against main")
    assert main([*args, "--fail-on-drift"]) == 1
    assert main(["drift", "--pinned-model", str(pinned), "--model", str(pinned), "--fail-on-drift"]) == 0


def test_drift_command_reports_a_registry_it_cannot_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pinned = _model(tmp_path / "pinned", PINNED_YAML)
    assert main(["drift", "--pinned-model", str(pinned), "--model", str(tmp_path / "missing")]) == 2
    assert "drift check could not run" in capsys.readouterr().err
