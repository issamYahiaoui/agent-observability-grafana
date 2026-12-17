"""Contract C1 (trajectory) derived from normalised GenAI spans, and the scores given to it."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from beacon.domain.conventions import INFERENCE_OPERATIONS
from beacon.domain.spans import Span, StatusCode


@dataclass(frozen=True, slots=True)
class Step:
    index: int
    name: str
    error: str | None
    duration_ms: int
    type: str = "tool_call"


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
                    "arguments": {},
                    "result": None,
                    "error": s.error,
                    "duration_ms": s.duration_ms,
                }
                for s in self.steps
            ],
            "final_answer": "",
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


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _float(value: object) -> float:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0.0


def _task_id(root: Span) -> str:
    """The agent's name; C1 needs a non-empty task id, so fall back to the span name."""
    return str(root.attributes.get("gen_ai.agent.name") or root.name or "unknown")


def trajectory_from_spans(spans: Sequence[Span]) -> Trajectory | None:
    """Build a C1 trajectory from one trace. Returns None when the trace has no agent run."""
    root = next((s for s in spans if s.operation == "invoke_agent"), None)
    if root is None:
        return None
    tools = sorted((s for s in spans if s.operation == "execute_tool"), key=lambda s: s.start_ns)
    calls = [s for s in spans if s.operation in INFERENCE_OPERATIONS]
    model = next((str(s.attributes.get("gen_ai.request.model", "")) for s in calls), "")
    steps = tuple(
        Step(
            i,
            str(s.attributes.get("gen_ai.tool.name", s.name)),
            str(s.attributes.get("error.type"))
            if s.status is StatusCode.ERROR or "error.type" in s.attributes
            else None,
            round(s.duration_s * 1000),
        )
        for i, s in enumerate(tools)
    )
    return Trajectory(
        run_id=root.trace_id,
        task_id=_task_id(root),
        harness=str(root.attributes.get("beacon.source", "unknown")),
        model=model,
        steps=steps,
        stop_reason="error" if root.status is StatusCode.ERROR else "completed",
        input_tokens=sum(_int(s.attributes.get("gen_ai.usage.input_tokens")) for s in calls),
        output_tokens=sum(_int(s.attributes.get("gen_ai.usage.output_tokens")) for s in calls),
        cached_tokens=sum(_int(s.attributes.get("gen_ai.usage.cache_read.input_tokens")) for s in calls),
        duration_ms=round(root.duration_s * 1000),
        cost_usd=round(sum(_float(s.attributes.get("beacon.cost.usd")) for s in calls), 6),
        root_span_id=root.span_id,
    )
