"""Captured message lines of one trace, matched to the tool calls and the answer they belong to."""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

from beacon.domain.runs import ARGUMENTS_HASH, is_tool_call, tool_name
from beacon.domain.spans import Span


@dataclass(frozen=True, slots=True)
class ContentLine:
    """One message line as the content stream stores it."""

    id: str
    span_id: str
    kind: str  # system | message | reasoning | tool_call | tool_result
    role: str  # system | user | assistant | tool
    direction: str  # input | output
    seq: int
    content: str
    tool: str = ""
    call_id: str = ""
    omitted: str = ""
    part: int = 0
    parts: int = 1


def join_lines(spans: Sequence[Span], lines: Iterable[ContentLine]) -> list[ContentLine]:
    """Whole messages of these spans, in order: repeated lines dropped, split ones joined.

    A message with a lost part is dropped: half of a JSON text is worse than a reported gap.
    """
    starts = {s.span_id: s.start_ns for s in spans}
    parts: dict[tuple[str, str], dict[int, ContentLine]] = {}
    for line in lines:
        if line.span_id in starts:
            parts.setdefault((line.span_id, line.id), {}).setdefault(line.part, line)
    whole = [
        replace(found[0], content="".join(found[i].content for i in sorted(found)), parts=1)
        for found in parts.values()
        if 0 in found and len(found) == found[0].parts
    ]
    return sorted(whole, key=lambda line: (starts[line.span_id], line.direction != "input", line.seq))


def _json(text: str) -> Any:
    """The JSON value in `text`, or the text itself. NaN and Infinity are not JSON: kept as text."""
    try:
        return json.loads(text, parse_constant=str)
    except (ValueError, RecursionError):
        return text


def _arguments(text: str) -> dict[str, Any]:
    value: object = _json(text) if text else {}
    if isinstance(value, dict):
        return cast(dict[str, Any], value)
    return {"value": value}


class ContentIndex:
    """Arguments and results by tool span id. A span that is absent has no captured content."""

    def __init__(self, spans: Sequence[Span], lines: Iterable[ContentLine]) -> None:
        self._lines = [line for line in join_lines(spans, lines) if not line.omitted]
        tools = sorted((s for s in spans if is_tool_call(s)), key=lambda s: s.start_ns)
        calls = self._match(tools, "tool_call")
        self._share_by_hash(tools, calls)
        self.arguments: dict[str, dict[str, Any]] = {k: _arguments(v) for k, v in calls.items()}
        self.results: dict[str, Any] = {k: _json(v) for k, v in self._match(tools, "tool_result").items()}

    def _match(self, tools: Sequence[Span], kind: str) -> dict[str, str]:
        """By span first, then by call id, then by tool name in order when the counts agree."""
        lines = [line for line in self._lines if line.kind == kind]
        own = {line.span_id: line.content for line in lines}
        found = {t.span_id: own[t.span_id] for t in tools if t.span_id in own}
        tool_ids = {t.span_id for t in tools}
        others = [line for line in lines if line.span_id not in tool_ids]
        by_call_id: dict[str, list[Span]] = {}
        by_name: dict[str, list[Span]] = {}
        for span in tools:
            if span.span_id not in found:
                call_id = str(span.attributes.get("gen_ai.tool.call.id", ""))
                group = by_call_id if call_id else by_name
                group.setdefault(call_id or tool_name(span), []).append(span)
        for call_id, spans in by_call_id.items():
            found |= _pair(spans, [line for line in others if line.call_id == call_id])
        for name, spans in by_name.items():
            # Without ids, the history in later inputs repeats a call and cannot be told apart.
            found |= _pair(spans, [x for x in others if x.tool == name and x.direction == "output"])
        return found

    @staticmethod
    def _share_by_hash(tools: Sequence[Span], calls: dict[str, str]) -> None:
        """Equal hashes mean equal arguments, so one captured call fills in its repeats."""
        hashes = {t.span_id: (tool_name(t), t.attributes.get(ARGUMENTS_HASH)) for t in tools}
        known = {hashes[span_id]: text for span_id, text in calls.items() if hashes[span_id][1]}
        for span_id, key in hashes.items():
            if span_id not in calls and key in known:
                calls[span_id] = known[key]

    def answer(self, model_span_id: str, run_span_id: str) -> str | None:
        """What the last model call wrote, else what the run returned.

        Structured output arrives as the arguments of a tool call that no tool ran.
        """
        for span_id, kind in (
            (model_span_id, "message"),
            (model_span_id, "tool_call"),
            (run_span_id, "message"),
        ):
            texts = [
                line.content
                for line in self._lines
                if (line.span_id, line.kind, line.direction) == (span_id, kind, "output")
            ]
            if texts:
                # A run span may hold every message of the run: only the last one is the answer.
                return texts[-1] if span_id == run_span_id else "\n".join(texts)
        return None


def _pair(spans: list[Span], lines: list[ContentLine]) -> dict[str, str]:
    """Texts for the spans that share a key: one for each, in order. Nothing when that is a guess."""
    texts = [line.content for line in lines if line.direction == "output"] or [x.content for x in lines]
    if len(spans) == 1:
        texts = list(dict.fromkeys(texts))  # one call, repeated in the history of later inputs
    if len(texts) != len(spans):
        return {}
    return {s.span_id: text for s, text in zip(spans, texts, strict=True)}
