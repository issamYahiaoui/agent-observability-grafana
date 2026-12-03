"""The agent overview dashboard's headline figures, computed from normalised spans.

The dashboard computes the same figures in Prometheus from metrics the collector derives from
these spans (docs/adr/0003); this module computes them directly, for one or a few traces.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from beacon.domain import conventions as c
from beacon.domain.spans import Span, StatusCode


@dataclass(frozen=True, slots=True)
class Overview:
    agent_runs: int
    run_duration_s: float | None
    inference_calls: int
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    cost_usd: float | None
    tool_calls: int
    tool_errors: int
    time_to_first_chunk_s: float | None

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def tool_error_rate(self) -> float | None:
        return self.tool_errors / self.tool_calls if self.tool_calls else None

    @property
    def cache_hit_share(self) -> float | None:
        return self.cached_tokens / self.input_tokens if self.input_tokens else None


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _failed(span: Span) -> bool:
    return span.status is StatusCode.ERROR or "error.type" in span.attributes


def overview(spans: Sequence[Span]) -> Overview:
    """Agent runs, longest run, tokens, cost, tool error rate and cache hit share."""
    runs = [s for s in spans if s.operation == "invoke_agent"]
    calls = [s for s in spans if s.operation in c.INFERENCE_OPERATIONS]
    tools = [s for s in spans if s.operation == "execute_tool"]
    costs = [v for s in spans if (v := _number(s.attributes.get("beacon.cost.usd"))) is not None]
    first_chunks = [
        v
        for s in calls
        if (v := _number(s.attributes.get("gen_ai.response.time_to_first_chunk"))) is not None
    ]
    return Overview(
        agent_runs=len(runs),
        run_duration_s=max((s.duration_s for s in runs), default=None),
        inference_calls=len(calls),
        input_tokens=sum(_int(s.attributes.get("gen_ai.usage.input_tokens")) for s in calls),
        output_tokens=sum(_int(s.attributes.get("gen_ai.usage.output_tokens")) for s in calls),
        cached_tokens=sum(_int(s.attributes.get("gen_ai.usage.cache_read.input_tokens")) for s in calls),
        cost_usd=sum(costs) if costs else None,
        tool_calls=len(tools),
        tool_errors=sum(1 for s in tools if _failed(s)),
        time_to_first_chunk_s=min(first_chunks, default=None),
    )
