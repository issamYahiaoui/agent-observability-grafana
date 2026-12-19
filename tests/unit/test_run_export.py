"""Exported tests are written to disk and run by a real pytest, against the published trajassert."""

import ast
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import trajassert

from beacon.domain.content import ContentLine
from beacon.domain.findings import FindingSettings
from beacon.domain.redaction import MASK, InvalidRedactionPatternError, Redactor
from beacon.domain.run_export import (
    ExportedRun,
    NoAgentRunError,
    NothingToTestError,
    export_run,
)
from beacon.domain.spans import AttributeValue, Span, StatusCode
from beacon.domain.trajectory import complete_trajectory
from tests.factories import agent, chat, span, tool

MS = 1_000_000


def at(span: Span, span_id: str, start: int, parent: str = "run") -> Span:
    return span.with_changes(
        span_id=span_id, parent_span_id=parent, start_ns=start * MS, end_ns=(start + 5) * MS
    )


def run(name: str = "Weather Agent") -> Span:
    return agent(name).with_changes(span_id="run", end_ns=1000 * MS)


def search(i: int, name: str = "search", error: str = "") -> Span:
    extra: dict[str, AttributeValue] = {"gen_ai.tool.call.id": f"call_{i}"}
    if error:
        extra["error.type"] = error
    return at(tool(name, extra), f"tool{i}", i * 10 + 5)


def model(i: int, extra: dict[str, AttributeValue] | None = None) -> Span:
    return at(chat(extra=extra), f"chat{i}", i * 10)


def line(span_id: str, kind: str, content: str, seq: int = 0, **more: Any) -> ContentLine:
    role = {"tool_call": "assistant", "tool_result": "tool"}.get(kind, "assistant")
    return ContentLine(
        id=f"{span_id}-{kind}-{seq}",
        span_id=span_id,
        kind=kind,
        role=role,
        direction=more.pop("direction", "output"),
        seq=seq,
        content=content,
        **more,
    )


def asked(i: int, args: str, name: str = "search") -> ContentLine:
    return line(f"chat{i}", "tool_call", args, tool=name, call_id=f"call_{i}")


def returned(i: int, result: str) -> ContentLine:
    return line(f"tool{i}", "tool_result", result, call_id=f"call_{i}")


def looping() -> tuple[list[Span], list[ContentLine]]:
    spans = [run(), *(s for i in range(4) for s in (model(i), search(i))), model(4)]
    lines = [x for i in range(4) for x in (asked(i, '{"q": "lisbon"}'), returned(i, '{"hits": []}'))]
    return spans, [*lines, line("chat4", "message", "Nothing found.")]


def run_pytest(folder: Path) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(folder)],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr


def write(exported: ExportedRun, folder: Path) -> None:
    for name, text in exported.files.items():
        (folder / name).write_text(text, encoding="utf-8")


def correct(exported: ExportedRun, folder: Path, **changes: Any) -> None:
    """Replace the recorded run by a fixed one, and number its steps again."""
    document = {**json.loads(exported.trajectory_json), **changes}
    document["steps"] = [{**step, "index": i} for i, step in enumerate(document["steps"])]
    (folder / exported.trajectory_name).write_text(json.dumps(document))


def steps_of(exported: ExportedRun) -> list[dict[str, Any]]:
    return json.loads(exported.trajectory_json)["steps"]


def assert_fails_then_passes(
    exported: ExportedRun, folder: Path, tests: Sequence[str], steps: list[dict[str, Any]], **fix: Any
) -> None:
    """Exactly these tests fail on the recorded run, and all pass on the corrected one."""
    write(exported, folder)
    code, output = run_pytest(folder)
    assert code == 1, output
    assert output.strip().splitlines()[-1].startswith(f"{len(tests)} failed in"), output
    for name in tests:
        assert f"::{name}" in output
    correct(exported, folder, steps=steps, **fix)
    code, output = run_pytest(folder)
    assert (code, f"{len(tests)} passed" in output) == (0, True), output


def test_a_looping_run_fails_until_the_loop_is_gone(tmp_path: Path) -> None:
    exported = export_run(*looping())
    stem = f"weather_agent_{'1' * 16}"
    assert sorted(exported.files) == [f"test_{stem}.py", f"{stem}.json"]
    assert exported.notes == ()
    steps = steps_of(exported)
    assert_fails_then_passes(exported, tmp_path, ["test_repeated_tool_call"], [*steps[:2], steps[-1]])


def test_a_run_on_tape_says_how_to_replay_it(tmp_path: Path) -> None:
    spans, lines = looping()
    wrapper = span("checkout test", {"beacon.tape.scope": "checkout/refund"}, span_id="wrapper")
    exported = export_run([*spans, wrapper], lines, tapes="my tapes")
    (note,) = exported.notes
    assert "my tapes/checkout/refund" in note
    assert note.endswith("tape serve --mode replay --tapes 'my tapes'")
    assert note in exported.test_source.replace("\\'", "'")
    write(exported, tmp_path)
    assert run_pytest(tmp_path)[0] == 1

    plain = export_run(spans, lines)
    for not_a_scope in ("", "../../etc", "a/../b", "/abs", "a b"):
        bad = wrapper.with_changes(attributes={"beacon.tape.scope": not_a_scope})
        assert export_run([*spans, bad], lines) == plain


def test_a_tool_that_kept_failing(tmp_path: Path) -> None:
    spans = [run(), *(s for i in range(3) for s in (model(i), search(i, error="Timeout"))), model(3)]
    lines = [*(asked(i, f'{{"q": {i}}}') for i in range(3)), line("chat3", "message", "Sorry.")]
    exported = export_run(spans, lines)
    fixed = [{**s, "error": None} for s in steps_of(exported)]
    assert_fails_then_passes(exported, tmp_path, ["test_repeated_tool_failure"], fixed)


def test_a_single_tool_failure_no_rule_covers(tmp_path: Path) -> None:
    spans = [run(), model(0), search(0, error="Timeout"), model(1)]
    exported = export_run(spans, [asked(0, "{}"), line("chat1", "message", "Sorry.")])
    fixed = [{**s, "error": None} for s in steps_of(exported)]
    assert_fails_then_passes(exported, tmp_path, ["test_tool_failure"], fixed)


def test_budgets_context_and_a_missing_answer(tmp_path: Path) -> None:
    heavy: dict[str, AttributeValue] = {"gen_ai.usage.input_tokens": 120_000, "beacon.cost.usd": 2.0}
    spans = [run(), model(0, heavy), search(0), search(1)]
    lines = [asked(0, "{}"), line("chat0", "tool_call", '{"a": 1}', 1, tool="search", call_id="call_1")]
    exported = export_run(spans, lines, FindingSettings(max_steps=2))
    assert json.loads(exported.trajectory_json)["final_answer"] is None
    chat_step, tool_step, _ = steps_of(exported)
    fixed = [{**chat_step, "arguments": {"input_tokens": 900}}, tool_step]
    assert_fails_then_passes(
        exported,
        tmp_path,
        ["test_no_answer", "test_step_budget", "test_context_limit", "test_cost_budget"],
        fixed,
        final_answer="Sunny.",
        usage={"cost_usd": 0.01},
    )


def test_limits_hold_for_one_agent_run_among_several(tmp_path: Path) -> None:
    """The file holds both runs, so the other agent's identical calls must not use up the limit."""
    spans, lines = looping()
    sub = agent("researcher").with_changes(
        span_id="sub", parent_span_id="run", start_ns=200 * MS, end_ns=300 * MS
    )
    spans += [sub, *(at(search(i), f"tool{i}", 200 + i, "sub") for i in (7, 8)), at(chat(), "c", 250, "sub")]
    same = [line(f"tool{i}", "tool_call", '{"q": "lisbon"}') for i in (7, 8)]
    exported = export_run(spans, [*lines, *same, line("c", "message", "Done.")])
    assert exported.notes == ("results were not captured for 2 of 6 tool calls",)
    steps = steps_of(exported)
    assert_fails_then_passes(exported, tmp_path, ["test_repeated_tool_call"], [*steps[:4], *steps[8:]])


def test_the_trajectory_is_complete_c1() -> None:
    spans, lines = looping()
    built = complete_trajectory(spans, lines)
    assert built is not None
    loaded = trajassert.load_c1(built[0].to_c1())
    assert (loaded.final_answer, loaded.stop_reason, len(loaded.steps)) == ("Nothing found.", "completed", 9)
    assert (loaded.steps[0].type, loaded.steps[0].name) == ("llm_call", "gpt-4o-mini")
    assert loaded.steps[0].arguments == {"input_tokens": 10, "output_tokens": 5}
    assert loaded.steps[1].arguments == {"q": "lisbon"}
    assert loaded.steps[1].result == {"hits": []}


def test_content_is_joined_deduplicated_and_matched() -> None:
    """Split lines, lines written twice, and calls without ids."""
    spans = [
        run(),
        model(0),
        at(tool("a"), "t1", 5),
        model(1),
        at(tool("a"), "t2", 15),
        model(2),
    ]
    half = line("chat0", "tool_call", '{"q": ', tool="a", parts=2)
    rest = line("chat0", "tool_call", '"x"}', tool="a", parts=2, part=1)
    lost = line("t2", "tool_result", "half of it", parts=2)
    answer = line("chat2", "message", "Yes.")
    lines = [rest, half, half, line("t1", "tool_result", "plain text"), lost, answer, answer]
    built = complete_trajectory(spans, lines)
    assert built is not None
    trajectory, missing = built
    tools = [s for s in trajectory.steps if s.type == "tool_call"]
    # two spans and one line without ids are not paired by guesswork
    assert [s.arguments for s in tools] == [{}, {}]
    assert [s.result for s in tools] == ["plain text", None]
    assert (missing.arguments, missing.results) == ({"t1", "t2"}, {"t2"})
    assert trajectory.final_answer == "Yes."

    with_span = [*lines, line("t1", "tool_call", '{"q": "x"}', tool="a")]
    built = complete_trajectory(spans, with_span)
    assert built is not None
    assert [s.arguments for s in built[0].steps if s.type == "tool_call"] == [{"q": "x"}, {}]


def test_structured_output_is_the_answer() -> None:
    last = model(0, {"gen_ai.response.finish_reasons": ["tool_calls"]})
    built = complete_trajectory([run(), last], [asked(0, '{"city": "Lisbon"}', "final_result")])
    assert built is not None
    assert built[0].final_answer == '{"city": "Lisbon"}'


SECRETS = {
    "openai": "sk-proj-abcdefghijklmnop1234",
    "aws": "AKIAIOSFODNN7EXAMPLE",
    "github": "ghp_abcdefghijklmnopqrstuvwxyz012345",
    "bearer": "Bearer abc.def-ghi_jkl012",
    "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl",
    "pem": "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
    "cut pem": "-----BEGIN PRIVATE KEY-----\nMIIEpAIBAAKCAQEA",
    "email": "jane.doe@example.com",
    "url": "postgres://admin:hunter2hunter2@db",
    "assignment": 'password = "correct horse battery"',
}


@pytest.mark.parametrize("secret", SECRETS.values(), ids=SECRETS.keys())
def test_common_secrets_are_masked(secret: str) -> None:
    masked = Redactor().text(f"before {secret} after")
    for part in ("abcdefghij", "IOSFODNN", "abc.def", "c2lnbmF0", "MIIE", "jane", "hunter2", "horse"):
        assert part not in masked
    assert MASK in masked
    assert masked.startswith("before ")


def test_ordinary_text_is_left_alone() -> None:
    value = {"q": "weather in Lisbon", "next_page": 2, "task-risk": "sk-1", "max_tokens": 100, "ok": True}
    assert Redactor().value(value) == value


def test_redaction_of_long_text_is_fast() -> None:
    """A 2 MB base64 blob must not make a pattern backtrack: this hangs if one does."""
    blob = "a" * 2_000_000
    assert Redactor().text(blob) == blob


def test_planted_secrets_do_not_reach_the_files(tmp_path: Path) -> None:
    key, email, account = SECRETS["openai"], SECRETS["email"], 4111111111111111
    spans, lines = looping()
    spans = [
        s.with_changes(attributes={**s.attributes, "gen_ai.agent.name": key}) if s.span_id == "run" else s
        for s in spans
    ]
    arguments = json.dumps({"password": "tiny", "to": [email], "account": account, "note": "ACME-42"})
    lines = [
        *(asked(i, arguments) for i in range(4)),
        returned(0, f"logged in with {key}"),
        returned(1, json.dumps({"nested": {"headers": {"Authorization": "Basic"}, key: "x"}})),
        line("chat4", "message", f"Sent to {email}"),
    ]
    exported = export_run(spans, lines, redactor=Redactor.with_patterns([r"ACME-\d+", r"\d{16}"]))
    written = "".join([*exported.files, *exported.files.values()])
    for secret in (key, email, str(account), "ACME-42", "tiny", "Basic", "abcdefghijklmnop"):
        assert secret not in written.replace("1" * 32, "").replace("1" * 16, "")
    assert MASK in written
    write(exported, tmp_path)
    assert run_pytest(tmp_path)[0] == 1


def test_an_invalid_pattern_is_refused() -> None:
    with pytest.raises(InvalidRedactionPatternError, match="invalid redaction pattern"):
        Redactor.with_patterns(["("])


def test_names_from_telemetry_cannot_become_code_or_paths(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    evil = f"x'\"\"\"\n\nopen({str(marker)!r}, 'w')\n#{{1/0}}\\"
    spans = [run(f"../../{evil}"), *(search(i, name=evil) for i in range(3)), model(9)]
    lines = [line(f"tool{i}", "tool_call", json.dumps({evil: evil})) for i in range(3)]
    exported = export_run(spans, lines)
    for name in exported.files:
        assert Path(name).name == name
        assert name.replace("_", "").replace(".", "").isalnum()
    ast.parse(exported.test_source)
    write(exported, tmp_path)
    code, output = run_pytest(tmp_path)
    assert (code, "1 failed" in output, marker.exists()) == (1, True, False), output


def test_without_messages_the_error_says_what_is_missing() -> None:
    spans, _ = looping()
    with pytest.raises(NothingToTestError) as raised:
        export_run(spans, [])
    assert "arguments were not captured for 4 of 4 tool calls" in str(raised.value)
    assert "BEACON_CAPTURE_CONTENT=true" in str(raised.value)


def test_checks_that_need_no_messages_are_exported_without_them(tmp_path: Path) -> None:
    spans, _ = looping()
    exported = export_run(spans, [], FindingSettings(max_steps=8))
    assert "def test_repeated_tool_call" not in exported.test_source
    assert exported.notes
    assert_fails_then_passes(exported, tmp_path, ["test_step_budget"], steps_of(exported)[:8])


def test_runs_that_cannot_be_exported() -> None:
    with pytest.raises(NoAgentRunError):
        export_run([chat()], [])
    with pytest.raises(NothingToTestError):
        export_run([run(), model(0)], [line("chat0", "message", "Hi.")])


def test_a_run_that_ended_in_error(tmp_path: Path) -> None:
    failed = run().with_changes(status=StatusCode.ERROR)
    exported = export_run([failed, model(0)], [line("chat0", "message", "Hi.")])
    assert json.loads(exported.trajectory_json)["stop_reason"] == "error"
    assert_fails_then_passes(
        exported,
        tmp_path,
        ["test_no_answer"],
        steps_of(exported),
        final_answer="Hi.",
        stop_reason="completed",
    )
