"""Turn a failed run into a pytest file that fails for the same reason the run did.

The test is written against `trajassert` and reads the run from a C1 trajectory next to it. Every
name and text that came from telemetry is redacted first and only enters the source through
`repr`, so a tool name cannot become code.
"""

import json
import re
import shlex
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from beacon.domain.content import ContentIndex, ContentLine
from beacon.domain.context_windows import context_window
from beacon.domain.findings import Finding, FindingSettings, find_problems
from beacon.domain.redaction import Redactor
from beacon.domain.runs import ARGUMENTS_HASH, agent_runs, is_tool_call, model_name, tape_scope
from beacon.domain.spans import Span
from beacon.domain.trajectory import Missing, Trajectory, complete_trajectory


class ExportError(ValueError):
    """This trace cannot be exported as a test. The message says why, for the user to read."""


class NoAgentRunError(ExportError):
    """The trace has no invoke_agent span."""


class NothingToTestError(ExportError):
    """No rule found a problem and no tool call failed."""


@dataclass(frozen=True, slots=True)
class ExportedRun:
    """Two files for the same folder. `notes` says what is missing from them."""

    test_name: str
    test_source: str
    trajectory_name: str
    trajectory_json: str
    notes: tuple[str, ...] = ()

    @property
    def files(self) -> dict[str, str]:
        return {self.test_name: self.test_source, self.trajectory_name: self.trajectory_json}


@dataclass(frozen=True, slots=True)
class _Check:
    name: str
    reason: str
    body: str


@dataclass(frozen=True, slots=True)
class _Run:
    """What the checks are written from: the spans, and the steps as the file will hold them."""

    spans: dict[str, Span]
    steps: dict[str, dict[str, Any]]  # redacted C1 steps by span id
    settings: FindingSettings


def export_run(
    spans: Sequence[Span],
    lines: Sequence[ContentLine],
    settings: FindingSettings | None = None,
    redactor: Redactor | None = None,
    tapes: str = "tapes",
) -> ExportedRun:
    """Export one finished trace; raises an `ExportError` when there is nothing to write.

    `tapes` is the tape folder of a run that went through llm-replay-proxy.
    """
    limits = settings or FindingSettings()
    mask = redactor or Redactor()
    complete = complete_trajectory(spans, lines)
    if complete is None:
        raise NoAgentRunError(
            "this trace has no agent run (no invoke_agent span), so there is no run to test"
        )
    trajectory, missing = complete
    document = _redacted(trajectory, mask)
    steps = {s.span_id: d for s, d in zip(trajectory.steps, document["steps"], strict=True)}
    run = _Run({s.span_id: s for s in spans}, steps, limits)

    notes = _missing_notes(trajectory, missing)
    findings = find_problems(_with_hashes(spans, lines), limits)
    checks = [_check(f, run, mask) for f in findings] or _failed_tool_checks(run)
    if not checks:
        message = "no rule found a problem in this run and no tool call failed"
        if missing.arguments:
            message += f". Repeated calls could not be checked: {notes[0]}. {_CAPTURE_HINT}"
        raise NothingToTestError(message)

    replay = ""
    if scope := tape_scope(spans):
        replay = (
            f"The model's answers are on tape in {tapes}/{scope}. To run the agent again without a provider: "
            f"tape serve --mode replay --tapes {shlex.quote(tapes)}"
        )
        notes = (*notes, replay)
    stem = f"{_file_part(document['task_id'])}_{_file_part(document['run_id'])[:16]}"
    data_name = f"{stem}.json"
    return ExportedRun(
        test_name=f"test_{stem}.py",
        test_source=_source(document["run_id"], data_name, checks, replay),
        trajectory_name=data_name,
        trajectory_json=json.dumps(document, indent=2) + "\n",
        notes=notes,
    )


def _with_hashes(spans: Sequence[Span], lines: Sequence[ContentLine]) -> list[Span]:
    """The trace store has no arguments hash, so calls are compared by their captured arguments."""
    known = ContentIndex(spans, lines).arguments
    return [
        s.with_changes(
            attributes={ARGUMENTS_HASH: json.dumps(known[s.span_id], sort_keys=True), **s.attributes}
        )
        if s.span_id in known
        else s
        for s in spans
    ]


_CAPTURE_HINT = "Set BEACON_CAPTURE_CONTENT=true and run the agent again"


def _redacted(trajectory: Trajectory, mask: Redactor) -> dict[str, Any]:
    """The C1 document with every free text masked. Fields of the contract itself are kept."""
    document = trajectory.to_c1()
    for key in ("run_id", "task_id", "harness", "model", "final_answer"):
        document[key] = mask.value(document[key])
    for step in document["steps"]:
        for key in ("name", "result", "error"):
            step[key] = mask.value(step[key])
        if step["type"] == "tool_call":
            step["arguments"] = mask.value(step["arguments"])
    return document


def _missing_notes(trajectory: Trajectory, missing: Missing) -> tuple[str, ...]:
    total = sum(1 for s in trajectory.steps if s.type == "tool_call")
    notes: list[str] = []
    if missing.arguments:
        notes.append(f"arguments were not captured for {len(missing.arguments)} of {total} tool calls")
    if missing.results:
        notes.append(f"results were not captured for {len(missing.results)} of {total} tool calls")
    if missing.final_answer:
        notes.append("the final answer was not captured")
    return tuple(notes)


def _check(finding: Finding, run: _Run, mask: Redactor) -> _Check:
    """The check that fails for this finding."""
    limits = run.settings
    match finding.rule:
        case "no_answer":
            body = 'expect(run).final_answer(contains="")  # any answer will do'
        case "cost_budget":
            body = f"expect(run).cost_under({limits.cost_budget_usd!r})"
        case "step_budget":
            allowed = _allowed(len(run.steps), len(_calls_beside(finding, run)), limits.max_steps)
            body = f"expect(run).max_steps({allowed})"
        case "context_limit":
            body = _context_body(finding, run)
        case "repeated_tool_failure":
            body = _failure_body(finding, run)
        case "repeated_tool_call":
            body = _repeat_body(finding, run)
    return _Check(finding.rule, mask.text(finding.title), body)


def _allowed(in_trace: int, in_run: int, limit: int) -> int:
    """A limit for one agent run, as a limit for the trajectory, which holds every run's steps.

    With a single agent run this is the limit itself.
    """
    return in_trace - in_run + limit


def _calls_beside(finding: Finding, run: _Run) -> list[Span]:
    """Every call of the agent run the finding points into."""
    runs = agent_runs(list(run.spans.values()))
    return next(list(r.calls) for r in runs if any(c.span_id == finding.span_id for c in r.calls))


def _same_tool_steps(finding: Finding, run: _Run) -> tuple[str, dict[str, dict[str, Any]], set[str]]:
    """The tool's name in the file, all its steps by span id, and the span ids in the same run."""
    name = run.steps[finding.span_id]["name"]
    steps = {
        span_id: step
        for span_id, step in run.steps.items()
        if step["name"] == name and step["type"] == "tool_call"
    }
    return name, steps, {c.span_id for c in _calls_beside(finding, run)} & steps.keys()


def _failure_body(finding: Finding, run: _Run) -> str:
    name, steps, in_run = _same_tool_steps(finding, run)
    failed = {span_id for span_id, step in steps.items() if step["error"] is not None}
    allowed = _allowed(len(failed), len(failed & in_run), run.settings.failures_in_a_row - 1)
    return (
        f"failed = [step.index for step in run.calls_to({name!r}) if step.failed]\n"
        f'assert len(failed) <= {allowed}, f"failed at steps {{failed}}"'
    )


def _arguments_key(step: dict[str, Any]) -> str:
    return json.dumps(step["arguments"], sort_keys=True)


def _repeat_body(finding: Finding, run: _Run) -> str:
    name, steps, in_run = _same_tool_steps(finding, run)
    # Counted on the redacted arguments, because those are what the test will read.
    repeated = _arguments_key(steps[finding.span_id])
    same = {span_id for span_id, step in steps.items() if _arguments_key(step) == repeated}
    allowed = _allowed(len(same), len(same & in_run), run.settings.repeated_calls - 1)
    return (
        "calls = Counter(json.dumps(step.arguments, sort_keys=True) "
        f"for step in run.calls_to({name!r}))\n"
        f'assert max(calls.values(), default=0) <= {allowed}, f"same arguments: {{calls.most_common(1)}}"'
    )


def _context_body(finding: Finding, run: _Run) -> str:
    span = run.spans[finding.span_id]
    window = context_window(model_name(span)) or 0
    name = run.steps[finding.span_id]["name"]
    # trajassert only counts tokens per run, and the window applies to each model call.
    return (
        "sizes = [\n"
        '    step.arguments.get("input_tokens", 0)\n'
        f'    for step in run.steps if step.type == "llm_call" and step.name == {name!r}\n'
        "]\n"
        f"assert max(sizes, default=0) <= {int(window * run.settings.context_share)}"
    )


def _failed_tool_checks(run: _Run) -> list[_Check]:
    """No rule fired, yet the user wants a test: then each tool that failed must stop failing."""
    failures = Counter(
        step["name"]
        for span_id, step in run.steps.items()
        if is_tool_call(run.spans[span_id]) and step["error"] is not None
    )
    return [
        _Check(
            "tool_failure",
            f"{name} failed {count} time{'s' if count > 1 else ''}",
            f"failed = [step.index for step in run.calls_to({name!r}) if step.failed]\n"
            'assert not failed, f"failed at steps {failed}"',
        )
        for name, count in failures.items()
    ]


def _file_part(text: str) -> str:
    """Letters, digits and "_" only, so a name from telemetry cannot leave the folder."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "run"


def _source(run_id: str, data_name: str, checks: Sequence[_Check], replay: str) -> str:
    about = (
        f"Exported by Beacon from run {run_id}. Each test fails for something that went wrong in "
        "that run. Record the fixed agent over the JSON file next to this one and they pass."
    )
    if replay:
        about += f" {replay}"
    used: Counter[str] = Counter()
    tests: list[str] = []
    for check in checks:
        used[check.name] += 1
        suffix = f"_{used[check.name]}" if used[check.name] > 1 else ""
        body = check.body.replace("\n", "\n    ")
        tests.append(
            f"def test_{check.name}{suffix}(run: Trajectory) -> None:\n    {check.reason!r}\n    {body}\n"
        )
    code = "\n\n".join(tests)
    stdlib = [
        m
        for m, used_by in (("import json", "json."), ("from collections import Counter", "Counter("))
        if used_by in code
    ]
    imports = "\n".join([*stdlib, "from pathlib import Path"])
    library = "Trajectory, expect, load_c1" if "expect(" in code else "Trajectory, load_c1"
    return (
        f"{about!r}\n\n{imports}\n\nimport pytest\nfrom trajassert import {library}\n\n\n"
        "@pytest.fixture\ndef run() -> Trajectory:\n"
        f"    return load_c1(Path(__file__).with_name({data_name!r}))\n\n\n{code}"
    )
