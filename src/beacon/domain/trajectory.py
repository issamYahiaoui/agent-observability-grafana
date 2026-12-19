"""Contract C1 (trajectory) derived from normalised GenAI spans, and the scores given to it."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from beacon.domain.content import ContentIndex, ContentLine
from beacon.domain.runs import Outcome, ending, is_model_call, is_tool_call, tool_name
from beacon.domain.spans import Span, StatusCode


@dataclass(frozen=True, slots=True)
class Step:
    index: int
    name: str
    error: str | None
    duration_ms: int
    type: str = "tool_call"
    arguments: dict[str, Any] = field(default_factory=dict[str, Any])
    result: Any = None  # any JSON value
    span_id: str = ""


@dataclass(frozen=True, slots=True)
class Trajectory:
    run_id: str
    task_id: str
    harness: str
    model: str
    steps: tuple[Step, ...]
    stop_reason: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    duration_ms: int
    cost_usd: float = 0.0
    root_span_id: str = ""
    final_answer: str | None = ""
    extra: dict[str, Any] = field(default_factory=dict[str, Any])

    def to_c1(self) -> dict[str, Any]:
        return {
            "schema_version": "1",
            "run_id": self.run_id,
            "task_id": self.task_id,
            "harness": self.harness,
            "model": self.model,
            "steps": [
                {
                    "index": s.index,
                    "type": s.type,
                    "name": s.name,
                    "arguments": s.arguments,
                    "result": s.result,
                    "error": s.error,
                    "duration_ms": s.duration_ms,
                }
                for s in self.steps
            ],
            "final_answer": self.final_answer,
            "stop_reason": self.stop_reason,
            "usage": {
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "cached_tokens": self.cached_tokens,
                "cost_usd": self.cost_usd,
            },
            "duration_ms": self.duration_ms,
        }


@dataclass(frozen=True, slots=True)
class Score:
    name: str
    value: float
    label: str | None = None
    explanation: str | None = None


def _task_id(root: Span) -> str:
    """The agent's name; C1 needs a non-empty task id, so fall back to the span name."""
    return str(root.attributes.get("gen_ai.agent.name") or root.name or "unknown")


def trajectory_from_spans(spans: Sequence[Span]) -> Trajectory | None:
    """Build a C1 trajectory from one trace. Returns None when the trace has no agent run."""
    root = next((s for s in spans if s.operation == "invoke_agent"), None)
    if root is None:
        return None
    tools = sorted((s for s in spans if is_tool_call(s)), key=lambda s: s.start_ns)
    calls = [s for s in spans if is_model_call(s)]
    model = next((str(s.attributes.get("gen_ai.request.model", "")) for s in calls), "")
    return Trajectory(
        run_id=root.trace_id,
        task_id=_task_id(root),
        harness=str(root.attributes.get("beacon.source", "unknown")),
        model=model,
        steps=tuple(_tool_step(i, s) for i, s in enumerate(tools)),
        stop_reason="error" if root.status is StatusCode.ERROR else "completed",
        input_tokens=sum(int(s.number("gen_ai.usage.input_tokens")) for s in calls),
        output_tokens=sum(int(s.number("gen_ai.usage.output_tokens")) for s in calls),
        cached_tokens=sum(int(s.number("gen_ai.usage.cache_read.input_tokens")) for s in calls),
        duration_ms=round(root.duration_s * 1000),
        cost_usd=round(sum(s.number("beacon.cost.usd") for s in calls), 6),
        root_span_id=root.span_id,
    )


def _tool_step(index: int, span: Span) -> Step:
    error = str(span.attributes.get("error.type", "error")) if span.failed else None
    return Step(index, tool_name(span), error, round(span.duration_s * 1000), span_id=span.span_id)


@dataclass(frozen=True, slots=True)
class Missing:
    """What the captured messages did not hold, so the trajectory has a gap there."""

    arguments: frozenset[str] = frozenset()  # span ids of tool calls
    results: frozenset[str] = frozenset()  # span ids of tool calls that did not fail
    final_answer: bool = False


def complete_trajectory(
    spans: Sequence[Span], lines: Sequence[ContentLine]
) -> tuple[Trajectory, Missing] | None:
    """The whole run: model calls as steps too, with arguments, results and the final answer.

    Model calls are `llm_call` steps that carry their token counts as arguments. The final answer
    is None when the run ended without one, or when it was not captured.
    """
    ordered = sorted(spans, key=lambda s: s.start_ns)
    base = trajectory_from_spans(ordered)
    end = ending(ordered)
    if base is None:
        return None
    tools = [s for s in ordered if is_tool_call(s)]
    content = ContentIndex(ordered, lines)
    steps = tuple(
        _complete_step(i, s, content)
        for i, s in enumerate(s for s in ordered if is_tool_call(s) or is_model_call(s))
    )
    answer: str | None = None
    answered = False
    if end is not None and end.outcome is Outcome.ANSWERED:
        answered = True
        answer = content.answer(end.span.span_id, end.run.span_id)
    started = next(s.start_ns for s in ordered if s.span_id == base.root_span_id)
    finished = max(s.end_ns for s in ordered if s.operation == "invoke_agent")
    trajectory = replace(
        base,
        steps=steps,
        stop_reason="error" if end is not None and end.outcome is Outcome.ERROR else "completed",
        duration_ms=round((finished - started) / 1e6),
        final_answer=answer,
    )
    missing = Missing(
        arguments=frozenset(s.span_id for s in tools if s.span_id not in content.arguments),
        results=frozenset(s.span_id for s in tools if s.span_id not in content.results and not s.failed),
        final_answer=answered and answer is None,
    )
    return trajectory, missing


def _complete_step(index: int, span: Span, content: ContentIndex) -> Step:
    if is_tool_call(span):
        return replace(
            _tool_step(index, span),
            arguments=content.arguments.get(span.span_id, {}),
            result=content.results.get(span.span_id),
        )
    tokens = {
        "input_tokens": int(span.number("gen_ai.usage.input_tokens")),
        "output_tokens": int(span.number("gen_ai.usage.output_tokens")),
    }
    return replace(_tool_step(index, span), name=llm_step_name(span), type="llm_call", arguments=tokens)


def llm_step_name(span: Span) -> str:
    return str(span.attributes.get("gen_ai.request.model") or span.name)
