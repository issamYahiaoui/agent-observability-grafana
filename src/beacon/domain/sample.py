"""Turn recorded fixtures into fresh, plausible traffic for the demo stack."""

import random
from collections.abc import Sequence

from beacon.domain.spans import AttributeValue, Span, StatusCode


def is_tool_span(span: Span) -> bool:
    """Tool executions in recorded (not yet normalised) telemetry, whatever the SDK."""
    return (
        span.attributes.get("gen_ai.operation.name") == "execute_tool"
        or span.attributes.get("openinference.span.kind") == "TOOL"
        or span.attributes.get("ai.operationId") == "ai.toolCall"
        or span.name == "claude_code.tool.execution"
    )


def _failed(attrs: dict[str, AttributeValue], span: Span) -> dict[str, AttributeValue]:
    if span.name == "claude_code.tool.execution":
        return {**attrs, "success": False, "error_class": "ToolError"}
    return {**attrs, "error.type": "ToolError"}


#: Where SDKs put a conversation id, when they send one.
CONVERSATION_KEYS = ("gen_ai.conversation.id", "conversation.id", "session.id")


def conversation_id(spans: Sequence[Span]) -> str:
    """The conversation a recorded or replayed trace belongs to, or "" when its SDK sends none."""
    found = (s.attributes.get(key) for s in spans for key in CONVERSATION_KEYS)
    return next((str(v) for v in found if v), "")


def _new_id(rng: random.Random, hex_len: int) -> str:
    return f"{rng.getrandbits(hex_len * 4):0{hex_len}x}"


def replay_trace(
    spans: Sequence[Span],
    *,
    start_ns: int,
    rng: random.Random,
    speed: float = 1.0,
    fail_tools: bool = False,
    service_name: str | None = None,
    conversation: str | None = None,
) -> list[Span]:
    """Copy one recorded trace with new ids, starting at `start_ns`, durations scaled by `speed`.

    With `fail_tools`, tool spans end in error so the tool error rate panel has something to show.
    With `service_name`, the copy is reported by that service. A recorded conversation id becomes
    `conversation`, or a new id: otherwise every replay would join the same conversation.
    """
    if not spans:
        return []
    origin = min(s.start_ns for s in spans)
    trace_ids = {s.trace_id: _new_id(rng, 32) for s in spans}
    span_ids = {s.span_id: _new_id(rng, 16) for s in spans}
    conversation = conversation or _new_id(rng, 16)
    out: list[Span] = []
    for s in spans:
        attrs: dict[str, AttributeValue] = dict(s.attributes)
        attrs.update({key: conversation for key in CONVERSATION_KEYS if key in attrs})
        status = s.status
        if fail_tools and is_tool_span(s):
            status = StatusCode.ERROR
            attrs = _failed(attrs, s)
        resource = {**s.resource, "service.name": service_name} if service_name else s.resource
        out.append(
            s.with_changes(
                trace_id=trace_ids[s.trace_id],
                span_id=span_ids[s.span_id],
                parent_span_id=span_ids.get(s.parent_span_id, ""),
                start_ns=start_ns + round((s.start_ns - origin) * speed),
                end_ns=start_ns + round((s.end_ns - origin) * speed),
                attributes=attrs,
                resource=resource,
                status=status,
            )
        )
    return out


def edit_text(spans: Sequence[Span], old: str, new: str) -> list[Span]:
    """The same trace with `old` replaced in every text attribute, such as another system prompt."""
    return [
        s.with_changes(
            attributes={k: v.replace(old, new) if isinstance(v, str) else v for k, v in s.attributes.items()}
        )
        for s in spans
    ]


def loop_tool(spans: Sequence[Span], times: int) -> list[Span]:
    """The same trace, but its first tool call is made `times` times in a row with the same arguments."""
    first = min((s for s in spans if is_tool_span(s)), key=lambda s: s.start_ns, default=None)
    if first is None:
        return list(spans)
    step = first.end_ns - first.start_ns + 1
    delay = step * (times - 1)
    out = [
        s.with_changes(
            start_ns=s.start_ns + (delay if s.start_ns >= first.end_ns else 0),
            end_ns=s.end_ns + (delay if s.end_ns > first.end_ns else 0),
        )
        for s in spans
    ]
    copies = (
        first.with_changes(
            span_id=f"{n:016x}", start_ns=first.start_ns + n * step, end_ns=first.end_ns + n * step
        )
        for n in range(1, times)
    )
    return [*out, *copies]


def jitter_tokens(spans: Sequence[Span], rng: random.Random) -> list[Span]:
    """Vary token counts by up to ±30% so charts are not flat lines."""
    keys = (
        "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens",
        "llm.token_count.prompt",
        "llm.token_count.completion",
        "ai.usage.inputTokens",
        "ai.usage.outputTokens",
        "input_tokens",
        "output_tokens",
    )
    out: list[Span] = []
    for s in spans:
        attrs: dict[str, AttributeValue] = dict(s.attributes)
        factor = rng.uniform(0.7, 1.3)
        for key in keys:
            value = attrs.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                attrs[key] = max(1, round(value * factor))
        out.append(s.with_changes(attributes=attrs))
    return out
