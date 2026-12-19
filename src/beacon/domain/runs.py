"""Which agent run each span of a trace belongs to, and how the trace's last run ended."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from beacon.domain.conventions import INFERENCE_OPERATIONS
from beacon.domain.spans import Span

#: Set by the collector on tool calls, because the arguments themselves are message text.
ARGUMENTS_HASH = "beacon.tool.arguments_hash"
#: Set by an agent whose model calls go through llm-replay-proxy: which of its tapes hold the run.
TAPE_SCOPE = "beacon.tape.scope"
_SCOPE = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")

#: Finish reasons compared in lower case with "_" for "-" ("tool-calls", "MAX_TOKENS").
_LENGTH_STOPS = frozenset(
    {"length", "max_tokens", "max_output_tokens", "model_length", "model_context_window_exceeded"}
)
_TOOL_STOPS = frozenset({"tool_calls", "tool_call", "tool_use", "function_call"})


def is_model_call(span: Span) -> bool:
    return span.operation in INFERENCE_OPERATIONS


def is_tool_call(span: Span) -> bool:
    return span.operation == "execute_tool"


def is_agent_run(span: Span) -> bool:
    return span.operation == "invoke_agent"


def tape_scope(spans: Sequence[Span]) -> str | None:
    """The run's tape scope. It names a folder, so one that Tape would refuse is ignored."""
    scopes = (str(s.attributes.get(TAPE_SCOPE, "")) for s in spans)
    return next((s for s in scopes if _SCOPE.fullmatch(s) and not {".", ".."} & set(s.split("/"))), None)


def tool_name(span: Span) -> str:
    return str(span.attributes.get("gen_ai.tool.name", span.name))


def model_name(span: Span) -> str:
    return str(
        span.attributes.get("gen_ai.response.model") or span.attributes.get("gen_ai.request.model") or ""
    )


def _ancestors(span: Span, by_id: dict[str, Span]) -> list[Span]:
    """Parent first. Stops at a missing parent and at a loop in malformed telemetry."""
    found: list[Span] = []
    seen = {span.span_id}
    while (parent := by_id.get(span.parent_span_id)) is not None and parent.span_id not in seen:
        seen.add(parent.span_id)
        found.append(parent)
        span = parent
    return found


@dataclass(frozen=True, slots=True)
class AgentRun:
    """One invoke_agent span and the model and tool calls it made itself, by start time.

    Calls of a sub-agent belong to the sub-agent. `span` is None for calls outside any agent.
    """

    span: Span | None
    calls: tuple[Span, ...]

    @property
    def name(self) -> str:
        if self.span is None:
            return "the agent"
        return str(self.span.attributes.get("gen_ai.agent.name") or self.span.name)


def agent_runs(spans: Sequence[Span]) -> list[AgentRun]:
    """Every agent run of one trace, plus one entry for calls made outside any run."""
    by_id = {s.span_id: s for s in spans}
    owners: dict[str, Span | None] = {s.span_id: s for s in spans if is_agent_run(s)}
    calls: dict[str, list[Span]] = {}
    for span in sorted(spans, key=lambda s: s.start_ns):
        if is_model_call(span) or is_tool_call(span):
            owner = next((a for a in _ancestors(span, by_id) if is_agent_run(a)), None)
            calls.setdefault(owner.span_id if owner else "", []).append(span)
    if "" in calls:
        owners[""] = None
    return [AgentRun(owner, tuple(calls.get(key, ()))) for key, owner in owners.items()]


class Outcome(StrEnum):
    ANSWERED = "answered"
    TOOL_CALL = "tool_call"
    LENGTH = "length"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class Ending:
    """How the last top-level run ended, the span that shows it, and its last model call."""

    outcome: Outcome
    run: Span
    span: Span
    last_model_call: Span | None


def _finish_reasons(span: Span) -> set[str]:
    value = span.attributes.get("gen_ai.response.finish_reasons")
    items = re.findall(r"[\w.-]+", value) if isinstance(value, str) else value
    if not isinstance(items, list):
        return set()
    return {str(i).rsplit(".", 1)[-1].lower().replace("-", "_") for i in items}


def ending(spans: Sequence[Span]) -> Ending | None:
    """How the trace's work ended; None when it has no agent run to judge.

    Only the last top-level run counts: after a handoff, or on the next turn of a voice call, a
    later run carries on from one that ended on a tool call. A sub-agent called as a tool answers
    that tool, not the user, so its calls are left out.
    """
    by_id = {s.span_id: s for s in spans}
    calls: dict[str, list[Span]] = {}
    runs: dict[str, Span] = {}
    for span in spans:
        chain = [span, *_ancestors(span, by_id)]
        agents = [i for i, s in enumerate(chain) if is_agent_run(s)]
        if not agents or any(is_tool_call(s) for s in chain[1 : agents[-1]]):
            continue
        top = chain[agents[-1]]
        runs[top.span_id] = top
        if is_model_call(span) or is_tool_call(span):
            calls.setdefault(top.span_id, []).append(span)
    # A run without calls says nothing unless it failed: a spoken greeting has no model call.
    judged = [r for r in runs.values() if r.span_id in calls or r.failed]
    if not judged:
        return None
    run = max(judged, key=lambda r: r.start_ns)
    return _run_ending(run, calls.get(run.span_id, []))


def _run_ending(run: Span, calls: list[Span]) -> Ending:
    last = max((c for c in calls if is_model_call(c)), key=lambda c: c.start_ns, default=None)
    if run.failed:
        return Ending(Outcome.ERROR, run, run, last)
    tools = [c for c in calls if is_tool_call(c)]
    if last is None:
        return Ending(Outcome.TOOL_CALL, run, max(tools, key=lambda t: t.end_ns), None)
    if last.failed:
        return Ending(Outcome.ERROR, run, last, last)
    reasons = _finish_reasons(last)
    if reasons and reasons <= _LENGTH_STOPS:
        return Ending(Outcome.LENGTH, run, last, last)
    # The finish reason alone does not settle it. Google ADK reports "stop" for a call that asks for
    # a tool, and structured output ends on "tool_calls" with no tool to run. So a tool must have
    # run after the last model call; one that ran inside it counts only if the model stopped for it.
    stopped_for_tool = bool(reasons & _TOOL_STOPS)
    pending = [
        t for t in tools if t.start_ns >= last.start_ns and (stopped_for_tool or t.end_ns > last.end_ns)
    ]
    if pending:
        return Ending(Outcome.TOOL_CALL, run, max(pending, key=lambda t: t.end_ns), last)
    return Ending(Outcome.ANSWERED, run, last, last)
