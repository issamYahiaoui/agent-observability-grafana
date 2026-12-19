"""Messages as log lines: what `beacon serve` keeps in Loki, and what the Grafana plugin reads back."""

import hashlib
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace

from beacon.domain.messages import Message, agent_names, messages_of
from beacon.domain.spans import Span

#: Loki refuses lines over 256 KB by default. This is the longest content kept on one line, counted
#: as the bytes it takes once written as JSON, which leaves room for the other fields.
MAX_CONTENT_BYTES = 200_000
_MAX_FIELD = 256


@dataclass(frozen=True, slots=True)
class LogLine:
    time_ns: int
    body: str
    fields: dict[str, str] = field(default_factory=dict[str, str])
    #: What makes the line worth writing once: the message's id inside its conversation.
    key: tuple[str, str] = ("", "")
    #: A reply, or the question a call was made for: news to its trace even if the text was said before.
    fresh: bool = False

    def said_again(self) -> "LogLine":
        """The same text under an id of its own trace, for agents that do not send their history."""
        conversation, old = self.key
        new = hashlib.sha256(f"{self.fields['trace_id']}:{old}".encode()).hexdigest()[:16]
        # the id comes before any text in the body, so the first match is the id
        body = self.body.replace(old, new, 1)
        return replace(self, body=body, fields={**self.fields, "id": new}, key=(conversation, new))


def split_content(content: str, limit: int = MAX_CONTENT_BYTES) -> list[str]:
    """Cut a text into slices that each stay under `limit` bytes once written as JSON."""
    if len(content) * 6 <= limit or _encoded_size(content) <= limit:
        return [content]
    slices: list[str] = []
    start = 0
    while start < len(content):
        size = min(limit, len(content) - start)
        while (encoded := _encoded_size(content[start : start + size])) > limit:
            size = max(1, min(size - 1, size * limit // encoded))
        slices.append(content[start : start + size])
        start += size
    return slices


def _encoded_size(text: str) -> int:
    return len(json.dumps(text, ensure_ascii=False).encode("utf-8", "replace"))


def conversation_of(span: Span) -> str:
    return str(span.attributes.get("gen_ai.conversation.id") or "")


def _with_call_ids(per_span: list[tuple[Span, list[Message]]]) -> list[tuple[Span, list[Message]]]:
    """Some SDKs leave the call id off the tool span; take it from the model's matching request."""
    asked: dict[tuple[str, str, str], list[str]] = {}
    known = {m.call_id for s, ms in per_span if s.operation == "execute_tool" for m in ms if m.call_id}
    for span, messages in sorted(per_span, key=lambda p: p[0].start_ns):
        for m in messages:
            if m.kind == "tool_call" and m.direction == "output" and m.call_id and m.call_id not in known:
                asked.setdefault((span.trace_id, m.tool, m.content), []).append(m.call_id)
    out: list[tuple[Span, list[Message]]] = []
    for span, messages in per_span:
        call = next((m for m in messages if m.kind == "tool_call"), None)
        ids: list[str] = []
        if span.operation == "execute_tool" and call and not call.call_id:
            ids = asked.get((span.trace_id, call.tool, call.content), [])
        call_id = ids.pop(0) if ids else ""
        out.append((span, [replace(m, call_id=call_id) for m in messages] if call_id else messages))
    return out


def content_lines(spans: Sequence[Span]) -> Iterator[LogLine]:
    """One line per message, longest content split over several. Later repeats are left to the caller.

    Tool spans come first and agent runs last: an agent run repeats what its model calls said, and
    the copy on the model call is the one worth keeping.
    """
    rank = {"execute_tool": 0, "invoke_agent": 2, "invoke_workflow": 3}
    ordered = sorted(spans, key=lambda s: (rank.get(s.operation or "", 1), s.start_ns))
    names = agent_names(spans)
    read = [(s, messages_of(s, conversation_of(s) or s.trace_id)) for s in ordered]
    for span, messages in _with_call_ids(read):
        conversation = conversation_of(span)
        fields = {
            "trace_id": span.trace_id,
            "span_id": span.span_id,
            "conversation_id": conversation[:_MAX_FIELD],
            "agent": names.get(span.span_id, str(span.resource.get("service.name", "")))[:_MAX_FIELD],
        }
        inputs = [m for m in messages if m.direction == "input"]
        for seq, m in enumerate(messages):
            parts = split_content(m.content)
            for part, content in enumerate(parts):
                yield LogLine(
                    span.end_ns,
                    json.dumps(
                        {
                            "v": 1,
                            "id": m.id,
                            "kind": m.kind,
                            "role": m.role,
                            "direction": m.direction,
                            "seq": seq,
                            "content": content,
                            "tool": m.tool[:_MAX_FIELD],
                            "call_id": m.call_id[:_MAX_FIELD],
                            "omitted": m.omitted,
                        },
                        ensure_ascii=False,
                    ),
                    {**fields, "id": m.id, "part": str(part), "parts": str(len(parts))},
                    key=(conversation or span.trace_id, m.id),
                    fresh=m.direction == "output" or (m.role == "user" and m is inputs[-1]),
                )
