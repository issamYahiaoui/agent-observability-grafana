"""Rules that say why a finished run went wrong, read from its normalised spans alone."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from beacon.domain.context_windows import context_window
from beacon.domain.runs import (
    ARGUMENTS_HASH,
    AgentRun,
    Outcome,
    agent_runs,
    ending,
    is_model_call,
    is_tool_call,
    model_name,
    tool_name,
)
from beacon.domain.spans import Span

type Rule = Literal[
    "repeated_tool_call", "repeated_tool_failure", "cost_budget", "step_budget", "context_limit", "no_answer"
]
type Severity = Literal["warn", "fail"]


@dataclass(frozen=True, slots=True)
class FindingSettings:
    """When each rule speaks up. The defaults are starting points: set budgets to suit the agent."""

    #: Same tool, same arguments, this many times in one run. Twice is common and often meant
    #: (read a file, edit it, read it again).
    repeated_calls: int = 3
    #: Same tool failing this many times in a row. One retry after a failure is normal.
    failures_in_a_row: int = 3
    #: USD for the whole trace, sub-agents included, because that is what the run cost.
    cost_budget_usd: float = 1.0
    #: Model calls plus tool calls of one agent run: about 25 rounds of one call each.
    max_steps: int = 50
    #: Share of the context window one model call may fill, leaving room for the output.
    context_share: float = 0.8


@dataclass(frozen=True, slots=True)
class Finding:
    """One reason a run went wrong. The text holds names and numbers, never message text."""

    rule: Rule
    title: str
    detail: str
    span_id: str
    severity: Severity = "warn"


def find_problems(spans: Sequence[Span], settings: FindingSettings | None = None) -> list[Finding]:
    """Run every rule over the spans of one finished trace.

    `no_answer` is a "fail": the user got nothing. The other rules are a "warn": the run may
    still have answered.
    """
    limits = settings or FindingSettings()
    runs = agent_runs(spans)
    per_run: tuple[Callable[[AgentRun, FindingSettings], list[Finding]], ...] = (
        _repeated_calls,
        _repeated_failures,
        _step_budget,
        _context_limit,
    )
    return [
        *_no_answer(spans),
        *(finding for rule in per_run for run in runs for finding in rule(run, limits)),
        *_cost_budget(spans, limits),
    ]


def _repeated_calls(run: AgentRun, limits: FindingSettings) -> list[Finding]:
    groups: dict[tuple[str, str], list[Span]] = {}
    for call in filter(is_tool_call, run.calls):
        # Without a hash the arguments are unknown, so the call is not compared at all.
        if digest := call.attributes.get(ARGUMENTS_HASH):
            groups.setdefault((tool_name(call), str(digest)), []).append(call)
    return [
        Finding(
            "repeated_tool_call",
            f"{tool} called {len(calls)} times with the same arguments",
            f"In one run, {run.name} called {tool} {len(calls)} times with identical arguments. "
            "It is probably stuck in a loop.",
            calls[limits.repeated_calls - 1].span_id,
        )
        for (tool, _), calls in groups.items()
        if len(calls) >= limits.repeated_calls
    ]


def _longest_failure_streak(calls: Sequence[Span]) -> list[Span]:
    """The longest series of failures where each call started after the one before had failed.

    Calls are taken in the order they ended, so failures of one parallel batch count once.
    """
    longest: list[Span] = []
    streak: list[Span] = []
    for call in sorted(calls, key=lambda c: c.end_ns):
        if not call.failed:
            streak = []
        elif not streak or call.start_ns >= streak[-1].end_ns:
            streak = [*streak, call]
            longest = max(longest, streak, key=len)
    return longest


def _repeated_failures(run: AgentRun, limits: FindingSettings) -> list[Finding]:
    by_tool: dict[str, list[Span]] = {}
    for call in filter(is_tool_call, run.calls):
        by_tool.setdefault(tool_name(call), []).append(call)
    findings: list[Finding] = []
    for tool, calls in by_tool.items():
        streak = _longest_failure_streak(calls)
        if len(streak) >= limits.failures_in_a_row:
            findings.append(
                Finding(
                    "repeated_tool_failure",
                    f"{tool} failed {len(streak)} times in a row",
                    f"{run.name} kept calling {tool} after it failed, and it failed again each time"
                    f"{_error_note(streak[-1])}.",
                    streak[limits.failures_in_a_row - 1].span_id,
                )
            )
    return findings


def _step_budget(run: AgentRun, limits: FindingSettings) -> list[Finding]:
    if len(run.calls) <= limits.max_steps:
        return []
    models = sum(1 for c in run.calls if is_model_call(c))
    return [
        Finding(
            "step_budget",
            f"Run took {len(run.calls)} steps, over the limit of {limits.max_steps}",
            f"{run.name} made {models} model calls and {len(run.calls) - models} tool calls in one run.",
            run.calls[limits.max_steps].span_id,
        )
    ]


def _context_limit(run: AgentRun, limits: FindingSettings) -> list[Finding]:
    filled = [
        (call.number("gen_ai.usage.input_tokens") / window, window, call)
        for call in run.calls
        if is_model_call(call) and (window := context_window(model_name(call)))
    ]
    if not filled:
        return []
    share, window, call = max(filled, key=lambda f: f[0])
    if share <= limits.context_share:
        return []
    tokens = int(call.number("gen_ai.usage.input_tokens"))
    return [
        Finding(
            "context_limit",
            f"Input filled {share:.0%} of the model's context window",
            f"{run.name} sent {tokens:,} tokens to {model_name(call)}, which holds {window:,}. "
            "Answers get worse near the limit, and requests over it are refused.",
            call.span_id,
        )
    ]


def _cost_budget(spans: Sequence[Span], limits: FindingSettings) -> list[Finding]:
    calls = sorted(filter(is_model_call, spans), key=lambda s: s.start_ns)
    total = 0.0
    crossed: Span | None = None
    for call in calls:
        total += call.number("beacon.cost.usd")
        if crossed is None and total > limits.cost_budget_usd:
            crossed = call
    if crossed is None:
        return []
    return [
        Finding(
            "cost_budget",
            f"Run cost ${total:.2f}, over the budget of ${limits.cost_budget_usd:.2f}",
            f"{len(calls)} model calls added up to ${total:.4f}, sub-agents included. "
            "The linked call is the one that went over.",
            crossed.span_id,
        )
    ]


def _no_answer(spans: Sequence[Span]) -> list[Finding]:
    end = ending(spans)
    if end is None or end.outcome is Outcome.ANSWERED:
        return []
    agent = AgentRun(end.run, ()).name
    if end.outcome is Outcome.TOOL_CALL:
        title = "Run ended on a tool call, without an answer"
        detail = f"The last thing {agent} did was call {tool_name(end.span)}. No final answer followed."
    elif end.outcome is Outcome.LENGTH:
        title = "Answer was cut off at the token limit"
        detail = f"The last model call of {agent} ran out of tokens before the answer was complete."
    else:
        title = "Run ended with an error, without an answer"
        what = "The run" if end.span is end.run else "The last model call"
        detail = f"{what} of {agent} failed{_error_note(end.span)}."
    return [Finding("no_answer", title, detail, end.span.span_id, "fail")]


def _error_note(span: Span) -> str:
    error = span.attributes.get("error.type")
    return f" ({error})" if error else ""
