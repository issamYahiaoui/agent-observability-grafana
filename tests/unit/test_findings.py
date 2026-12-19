"""Every rule with a run that triggers it and a near miss that must not."""

import pytest

from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.otlp_json import parse_traces
from beacon.domain.context_windows import CONTEXT_WINDOWS, context_window
from beacon.domain.findings import Finding, FindingSettings, find_problems
from beacon.domain.fixtures import apply_snapshot
from beacon.domain.spans import AttributeValue, Span, StatusCode
from tests.factories import agent, chat, tool

MS = 1_000_000
HASH = "beacon.tool.arguments_hash"
FINISH = "gen_ai.response.finish_reasons"


def at(span: Span, span_id: str, start: int, end: int, parent: str = "run") -> Span:
    return span.with_changes(span_id=span_id, parent_span_id=parent, start_ns=start * MS, end_ns=end * MS)


def run(span_id: str = "run", parent: str = "", start: int = 0, name: str = "helper") -> Span:
    return at(agent(name), span_id, start, start + 10_000, parent)


def call(
    i: int, args: str = "h1", *, name: str = "search", parent: str = "run", failed: bool = False
) -> Span:
    extra: dict[str, AttributeValue] = {HASH: args} if args else {}
    if failed:
        extra["error.type"] = "Timeout"
    return at(tool(name, extra), f"{parent}-tool{i}", i * 10, i * 10 + 5, parent)


def model(i: int, parent: str = "run", model: str = "gpt-4o-mini", **attrs: AttributeValue) -> Span:
    extra = {k.replace("__", "."): v for k, v in attrs.items()}
    return at(chat(model, extra), f"{parent}-chat{i}", i * 10, i * 10 + 5, parent)


def finish(span: Span, *reasons: str) -> Span:
    return span.with_changes(attributes={**span.attributes, FINISH: list(reasons)})


def rules(spans: list[Span], settings: FindingSettings | None = None) -> list[str]:
    return [f.rule for f in find_problems(spans, settings)]


# repeated_tool_call


def test_same_tool_with_the_same_arguments_three_times() -> None:
    (found,) = find_problems([run(), *(call(i) for i in range(3)), model(9)])
    assert found == Finding(
        "repeated_tool_call",
        "search called 3 times with the same arguments",
        "In one run, helper called search 3 times with identical arguments. It is probably stuck in a loop.",
        "run-tool2",
        "warn",
    )


@pytest.mark.parametrize(
    "calls",
    [
        [call(0), call(1)],
        [call(0), call(1), call(2, "h2")],
        [call(0), call(1), call(2, name="fetch")],
        [call(0, ""), call(1, ""), call(2, "")],  # no hash: the arguments are unknown
    ],
    ids=["twice", "other arguments", "other tool", "no hash"],
)
def test_calls_that_only_look_repeated(calls: list[Span]) -> None:
    assert rules([run(), *calls, model(9)]) == []


def test_a_sub_agent_is_not_its_parents_loop() -> None:
    sub = run("sub", parent="run-tool0", start=1, name="researcher")
    spans = [run(), call(0), call(1), sub, call(2, parent="sub"), call(3, parent="sub"), model(9)]
    assert rules(spans) == []


# repeated_tool_failure


def test_same_tool_failing_three_times_in_a_row() -> None:
    spans = [run(), *(call(i, f"h{i}", failed=True) for i in range(3)), model(9)]
    (found,) = find_problems(spans)
    assert (found.rule, found.title, found.span_id) == (
        "repeated_tool_failure",
        "search failed 3 times in a row",
        "run-tool2",
    )
    assert "Timeout" in found.detail


def test_another_tool_in_between_does_not_hide_the_failures() -> None:
    failing = [call(i, f"h{i}", failed=True) for i in (0, 2, 4)]
    between = [call(i, f"h{i}", name="read") for i in (1, 3)]
    assert rules([run(), *failing, *between, model(9)]) == ["repeated_tool_failure"]


def test_a_success_in_between_is_not_a_row() -> None:
    spans = [run(), *(call(i, f"h{i}", failed=i != 2) for i in range(5)), model(9)]
    assert rules(spans) == []


def test_parallel_failures_are_one_attempt() -> None:
    batch = [at(call(i, f"h{i}", failed=True), f"t{i}", 0, 50 + i) for i in range(5)]
    assert rules([run(), *batch, model(9)]) == []


def test_failures_after_a_slow_parallel_one_still_count() -> None:
    slow = at(call(0, "h0", failed=True), "slow", 0, 60)
    spans = [run(), slow, *(call(i, f"h{i}", failed=True) for i in (1, 2, 3)), model(9)]
    assert rules(spans) == ["repeated_tool_failure"]


# cost_budget


def test_cost_counts_the_whole_trace() -> None:
    sub = run("sub", parent="run-tool0", start=1)
    spans = [
        run(),
        call(0),
        sub,
        model(1, parent="sub", beacon__cost__usd=0.6),
        model(2, beacon__cost__usd=0.5),
    ]
    (found,) = find_problems(spans)
    assert (found.rule, found.span_id) == ("cost_budget", "run-chat2")
    assert found.title == "Run cost $1.10, over the budget of $1.00"


def test_a_run_exactly_on_budget_is_fine() -> None:
    assert rules([run(), model(1, beacon__cost__usd=0.5), model(2, beacon__cost__usd=0.5)]) == []


# step_budget


def test_too_many_steps() -> None:
    spans = [run(), *(call(i, f"h{i}") for i in range(3)), model(8), model(9)]
    (found,) = find_problems(spans, FindingSettings(max_steps=4))
    assert (found.rule, found.span_id) == ("step_budget", "run-chat9")
    assert "2 model calls and 3 tool calls" in found.detail
    assert rules(spans, FindingSettings(max_steps=5)) == []


def test_steps_are_counted_per_agent_run() -> None:
    """A long voice call is many short runs in one trace, not one long run."""
    turns = [s for t in range(30) for s in (run(f"turn{t}", "call", t * 100), model(t * 10 + 1, f"turn{t}"))]
    assert rules(turns, FindingSettings(max_steps=2)) == []


# context_limit


@pytest.mark.parametrize(("tokens", "expected"), [(102_401, ["context_limit"]), (102_400, [])])
def test_input_close_to_the_context_window(tokens: int, expected: list[str]) -> None:
    assert rules([run(), model(1, gen_ai__usage__input_tokens=tokens)]) == expected


def test_context_limit_names_the_fullest_call() -> None:
    spans = [
        run(),
        model(1, gen_ai__usage__input_tokens=110_000),
        model(2, gen_ai__usage__input_tokens=120_000),
    ]
    (found,) = find_problems(spans)
    assert found.span_id == "run-chat2"
    assert found.title == "Input filled 94% of the model's context window"


def test_unknown_models_are_skipped() -> None:
    assert rules([run(), model(1, model="llama-9", gen_ai__usage__input_tokens=10**9)]) == []


def test_only_dated_snapshots_share_a_window() -> None:
    assert context_window("gpt-4o-2024-08-06") == CONTEXT_WINDOWS["gpt-4o"]
    assert context_window("claude-sonnet-4-5-20250929") == 200_000
    assert context_window("claude-sonnet-4-6") == 1_000_000
    assert context_window("gpt-4o-realtime-preview") is None
    assert context_window("") is None


# no_answer


@pytest.mark.parametrize(
    ("last", "title"),
    [
        ([model(1), call(2)], "Run ended on a tool call, without an answer"),
        ([finish(model(1), "stop"), call(2)], "Run ended on a tool call, without an answer"),  # ADK
        ([finish(model(1), "length")], "Answer was cut off at the token limit"),
        ([finish(model(1), "max_tokens")], "Answer was cut off at the token limit"),
        ([finish(model(1), "FinishReason.MAX_TOKENS")], "Answer was cut off at the token limit"),
        ([model(1, error__type="RateLimitError")], "Run ended with an error, without an answer"),
    ],
)
def test_runs_that_end_without_an_answer(last: list[Span], title: str) -> None:
    (found,) = find_problems([run(), *last])
    assert (found.rule, found.title, found.severity) == ("no_answer", title, "fail")
    assert found.span_id == last[-1].span_id


def test_a_failed_run_has_no_answer_even_after_a_clean_model_call() -> None:
    failed = run().with_changes(status=StatusCode.ERROR)
    assert [(f.rule, f.span_id) for f in find_problems([failed, model(1)])] == [("no_answer", "run")]


def test_a_tool_that_ran_inside_the_model_call() -> None:
    """The Vercel AI SDK runs tools before the model span closes; a realtime call answers after one."""
    inside = at(tool(), "t", 11, 13, "run-chat1")
    assert rules([run(), finish(model(1), "tool-calls"), inside]) == ["no_answer"]
    assert rules([run(), finish(model(1), "stop"), inside]) == []
    assert rules([run(), model(1), inside]) == []


@pytest.mark.parametrize(
    "spans",
    [
        pytest.param([run(), call(1), model(2)], id="answer without a finish reason"),
        pytest.param([run(), finish(model(1), "tool_calls")], id="structured output"),
        pytest.param([run(), finish(model(1), "length", "stop")], id="one complete choice"),
        pytest.param([run(), model(1, error__type="Timeout"), model(2)], id="retried model call"),
        pytest.param([run(), call(1, failed=True), model(2)], id="answer after a failed tool"),
        pytest.param(
            [run(), call(1), run("next", start=100), model(20, "next")], id="handoff or next voice turn"
        ),
        pytest.param(
            [run(), call(1), run("sub", "run", 20), model(3, "sub")], id="transfer to a nested agent"
        ),
        pytest.param([run(), model(1), run("greeting", start=100)], id="spoken turn without a model"),
        pytest.param([finish(model(1, parent=""), "length")], id="no agent run"),
        pytest.param([], id="empty trace"),
    ],
)
def test_runs_that_did_answer(spans: list[Span]) -> None:
    assert rules(spans) == []


def test_a_sub_agents_answer_is_not_the_runs_answer() -> None:
    """The sub-agent answered the tool call, then the parent never spoke."""
    sub = run("sub", parent="run-tool1", start=11)
    (found,) = find_problems([run(), call(1), sub, at(chat(), "c", 12, 14, "sub")])
    assert (found.rule, found.span_id) == ("no_answer", "run-tool1")


def test_a_parent_loop_in_the_telemetry_does_not_hang() -> None:
    assert rules([call(1, parent="run-tool1"), model(2, parent="run-tool1")]) == []


def test_recorded_fixtures_have_no_findings(fixtures: FixtureDirectory) -> None:
    """Every SDK and voice framework, as the collector normalises it. One tool error is not a row."""
    found = {
        f.name: find_problems(apply_snapshot(parse_traces(f.payload), f.expected or []))
        for f in fixtures.all()
    }
    assert {"livekit-agents", "pipecat", "google-adk", "claude-agent-sdk-tool-error"} <= found.keys()
    assert {name: f for name, f in found.items() if f} == {}


def test_cutting_the_last_model_call_off_any_agent_run_is_noticed(fixtures: FixtureDirectory) -> None:
    """The fixtures are judged, not skipped: without its answer each tool run has a finding."""
    judged = 0
    for f in fixtures.all():
        spans = apply_snapshot(parse_traces(f.payload), f.expected or [])
        if not {"execute_tool", "invoke_agent"} <= {s.operation for s in spans}:
            continue  # without an agent span nobody knows whether more was to come
        last = max(
            (s for s in spans if s.operation in {"chat", "generate_content"}), key=lambda s: s.start_ns
        )
        assert rules([s for s in spans if s is not last]) == ["no_answer"], f.name
        judged += 1
    assert judged == 9
