"""What was said: the messages and tool payloads on a span, whatever shape its SDK writes them in.

The collector renames what can be renamed; lists of messages come in four shapes, read here:
the conventions' own JSON, OpenInference's flattened keys, the Vercel AI SDK's model messages
and Claude Code's labelled text. Anything that cannot be read is kept as text, never dropped.
"""

import base64
import hashlib
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

from beacon.domain.conventions import INFERENCE_OPERATIONS
from beacon.domain.spans import Attributes, Span

CLAUDE_SCOPE = "com.anthropic.claude_code.tracing"


@dataclass(frozen=True, slots=True)
class Message:
    kind: str  # system | message | reasoning | tool_call | tool_result
    role: str  # system | user | assistant | tool
    direction: str  # input: sent to the model; output: produced by the model or the tool
    content: str
    tool: str = ""
    call_id: str = ""
    omitted: str = ""  # why `content` is empty, for parts that are not text
    id: str = ""


def _json(value: object) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except ValueError:
        return None


def _text(value: object) -> str:
    """A payload as text: strings as they are (JSON strings unquoted), the rest as compact JSON."""
    if value is None:
        return ""
    if isinstance(value, str):
        parsed = _json(value)
        if parsed is None or isinstance(parsed, int | float):
            return value
        value = parsed
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _dicts(value: object) -> list[dict[str, Any]]:
    items = cast("list[object]", value) if isinstance(value, list) else [value]
    return [cast("dict[str, Any]", i) for i in items if isinstance(i, dict)]


def _first(part: Mapping[str, Any], *keys: str) -> Any:
    return next((cast("object", part[k]) for k in keys if part.get(k) is not None), None)


def _role(raw: object) -> str:
    role = str(raw or "user").lower()
    aliases = {"human": "user", "ai": "assistant", "model": "assistant", "developer": "system"}
    role = aliases.get(role, role)
    return role if role in ("system", "user", "assistant", "tool") else "user"


def _plain(role: str, direction: str, text: str) -> Message:
    if role == "tool":
        return Message("tool_result", "tool", direction, text)
    return Message("system" if role == "system" else "message", role, direction, text)


def _tool_call(part: Mapping[str, Any], direction: str) -> Message:
    function = cast("dict[str, Any]", part.get("function") or {})
    arguments: Any = _first(part, "arguments", "input", "args") or function.get("arguments")
    if arguments is None and isinstance(encoded := part.get("agento11y.arguments_b64"), str):
        # the agento11y SDK's spelling for arguments that are not canonical JSON
        try:
            arguments = base64.b64decode(encoded).decode("utf-8", "replace")
        except ValueError:
            arguments = encoded
    return Message(
        "tool_call",
        "assistant",
        direction,
        _text(arguments),
        tool=str(_first(part, "name", "toolName") or function.get("name") or ""),
        call_id=str(_first(part, "id", "toolCallId") or ""),
    )


def _tool_result(part: Mapping[str, Any], direction: str) -> Message:
    result: Any = _first(part, "response", "result", "output", "content")
    wrapped = cast("dict[str, Any]", result) if isinstance(result, dict) else {}
    if set(wrapped) == {"type", "value"}:  # Vercel: {"type": "text", "value": ...}
        result = wrapped["value"]
    return Message(
        "tool_result",
        "tool",
        direction,
        _text(cast("object", result)),
        tool=str(_first(part, "name", "toolName") or ""),
        call_id=str(_first(part, "id", "toolCallId", "tool_call_id") or ""),
    )


def _part(part: Mapping[str, Any], role: str, direction: str) -> Message:
    """One part of a message, in the conventions' or the Vercel AI SDK's spelling."""
    kind = str(part.get("type", "text")).replace("-", "_")
    if kind == "tool_call":
        return _tool_call(part, direction)
    if kind in ("tool_call_response", "tool_result"):
        return _tool_result(part, direction)
    text = _first(part, "content", "text")
    if kind in ("reasoning", "thinking"):
        return Message("reasoning", "assistant", direction, _text(text))
    if kind == "text" and isinstance(text, str):
        return _plain(role, direction, text)
    modality = part.get("modality") or part.get("mime_type") or part.get("mediaType") or kind
    return replace(_plain(role, direction, ""), omitted=f"{modality} content is not kept")


def _message(message: Mapping[str, Any], direction: str) -> Iterator[Message]:
    role = _role(message.get("role"))
    parts = message.get("parts", message.get("content"))
    if role == "tool" and isinstance(parts, str):
        yield _tool_result(message, direction)
    elif isinstance(parts, str):
        yield _plain(role, direction, parts)
    elif isinstance(parts, list):
        for part in cast("list[object]", parts):
            if isinstance(part, str):
                yield _plain(role, direction, part)
            elif isinstance(part, dict):
                yield _part(cast("dict[str, Any]", part), role, direction)
    for call in _dicts(message.get("tool_calls") or []):
        yield _tool_call(call, direction)


def _messages(value: object, role: str, direction: str) -> Iterator[Message]:
    """A `gen_ai.*.messages` value: a list of messages, or text from an SDK that writes only text."""
    parsed = _json(value)
    messages = _dicts(parsed) if parsed is not None else []
    if not messages and value:
        yield _plain(role, direction, _text(value))
    for message in messages:
        yield from _message(message, direction)


def _system(value: object) -> Iterator[Message]:
    parts = _dicts(_json(value) or [])
    if not parts and value:
        yield _plain("system", "input", _text(value))
    for part in parts:
        yield _part(part, "system", "input")


_FLAT = re.compile(r"^llm\.(input|output)_messages\.(\d+)\.message\.(.+)$")
_FLAT_CALL = re.compile(r"^tool_calls\.(\d+)\.tool_call\.(?:function\.)?(id|name|arguments)$")
_FLAT_PART = re.compile(r"^contents\.(\d+)\.message_content\.(type|text)$")


def _openinference(attributes: Attributes) -> Iterator[Message]:
    """`llm.input_messages.0.message.tool_calls.0.tool_call.function.name` and its siblings."""
    found: dict[tuple[str, int], dict[str, Any]] = {}
    for key, value in attributes.items():
        match = _FLAT.match(key)
        if not match:
            continue
        message = found.setdefault((match[1], int(match[2])), {"flat_calls": {}, "flat_parts": {}})
        if call := _FLAT_CALL.match(match[3]):
            message["flat_calls"].setdefault(int(call[1]), {})[call[2]] = value
        elif part := _FLAT_PART.match(match[3]):
            message["flat_parts"].setdefault(int(part[1]), {})[part[2]] = value
        else:
            message[match[3]] = value
    for (direction, _), message in sorted(found.items()):
        content = message.get("content") or [message["flat_parts"][i] for i in sorted(message["flat_parts"])]
        calls = [message["flat_calls"][i] for i in sorted(message["flat_calls"])]
        yield from _message({**message, "content": content, "tool_calls": calls}, direction)


def _vercel(attributes: Attributes) -> Iterator[Message]:
    yield from _messages(attributes.get("ai.prompt.messages"), "user", "input")
    prompt = cast("dict[str, Any]", _json(attributes.get("ai.prompt")) or {})
    for system in (prompt.get("system"), prompt.get("instructions")):
        yield from _system(system)
    yield from _messages(prompt.get("messages") or prompt.get("prompt"), "user", "input")
    if reasoning := attributes.get("ai.response.reasoning"):
        yield Message("reasoning", "assistant", "output", _text(reasoning))
    if text := attributes.get("ai.response.text"):
        yield _plain("assistant", "output", str(text))
    if "ai.prompt.messages" in attributes:  # the run's span repeats every step's calls
        for call in _dicts(_json(attributes.get("ai.response.toolCalls")) or []):
            yield _tool_call(call, "output")


_CLAUDE_BLOCK = re.compile(r"(?:^|\n\n---\n\n)\[(USER|TOOL RESULT)(?:: ([^\]\n]*))?\]\n")


def _claude(span: Span) -> Iterator[Message]:
    """Claude Code labels the new messages of a request: `[USER]`, `[TOOL RESULT: <call id>]`."""
    a = span.attributes
    if system := a.get("user_system_prompt"):
        yield _plain("system", "input", str(system))
    if span.operation in INFERENCE_OPERATIONS:
        text = str(a.get("new_context", ""))
        blocks = list(_CLAUDE_BLOCK.finditer(text))
        ends = [*(b.start() for b in blocks[1:]), len(text)]
        for block, end in zip(blocks, ends, strict=False):  # no blocks: a request with nothing new
            content = text[block.end() : end]
            if block[1] == "TOOL RESULT":
                yield Message("tool_result", "tool", "input", content, call_id=block[2] or "")
            else:
                yield _plain("user", "input", content)
    elif prompt := a.get("user_prompt"):
        yield _plain("user", "input", str(prompt))
    if output := a.get("response.model_output"):
        yield _plain("assistant", "output", str(output))


def _pipecat(attributes: Attributes) -> Iterator[Message]:
    yield from _messages(attributes.get("input"), "user", "input")
    if output := attributes.get("output"):
        yield _plain("assistant", "output", str(output))


def _tool(span: Span) -> Iterator[Message]:
    a = span.attributes
    name, call_id = str(a.get("gen_ai.tool.name", "")), str(a.get("gen_ai.tool.call.id", ""))
    result: Any = a.get("gen_ai.tool.call.result")
    data = _json(result)
    if isinstance(data, dict):  # LangChain wraps a tool's result in its own message type
        fields = cast("dict[str, Any]", data)
        if fields.get("type") == "tool" and isinstance(fields.get("data"), dict):
            result = fields["data"].get("content")
            call_id = call_id or str(fields["data"].get("tool_call_id") or "")
    if (arguments := a.get("gen_ai.tool.call.arguments")) is not None:
        yield Message("tool_call", "assistant", "input", _text(arguments), name, call_id)
    if result is not None:
        yield Message("tool_result", "tool", "output", _text(result), name, call_id)


def _read(span: Span) -> Iterator[Message]:
    a = span.attributes
    if span.operation == "execute_tool":
        yield from _tool(span)
    elif span.scope == CLAUDE_SCOPE:
        yield from _claude(span)
    elif "gen_ai.input.messages" in a or "gen_ai.output.messages" in a:
        yield from _system(a.get("gen_ai.system_instructions"))
        yield from _messages(a.get("gen_ai.input.messages"), "user", "input")
        yield from _messages(a.get("gen_ai.output.messages"), "assistant", "output")
    elif span.scope == "ai":
        yield from _vercel(a)
    elif span.scope == "pipecat":
        yield from _pipecat(a)
    elif span.operation in INFERENCE_OPERATIONS:
        yield from _openinference(a)


def whole_characters(text: str) -> str:
    """Text cut in the middle of an emoji has half a character at the end, which no store takes."""
    return text.encode("utf-8", "replace").decode()


def message_id(scope: str, message: Message, occurrence: int) -> str:
    """The same message said again keeps its own id; the same message sent again does not get a new one."""
    fields = (scope, message.kind, message.role, message.tool, message.call_id, message.content, occurrence)
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:16]


def messages_of(span: Span, scope: str = "") -> list[Message]:
    """The messages on one GenAI span, in order, with ids that are stable inside `scope`.

    Every model call repeats the history, so an id counts how often the same text came before it in
    that call. Leaving the direction out makes a reply and its copy in the next call one message.
    Claude Code sends only what is new, so there the id also depends on the turn or the call.
    """
    if span.operation is None:
        return []
    seen: dict[str, int] = {}
    out: list[Message] = []
    for read in _read(span):
        message = replace(
            read,
            content=whole_characters(read.content),
            tool=whole_characters(read.tool),
            call_id=whole_characters(read.call_id),
        )
        if not message.content and not message.omitted and message.kind not in ("tool_call", "tool_result"):
            continue
        key = message_id(scope, message, 0)
        seen[key] = seen.get(key, 0) + 1
        own = scope
        if span.operation == "execute_tool" or (span.scope == CLAUDE_SCOPE and message.direction == "output"):
            own = f"{scope}:{span.span_id}"
        elif span.scope == CLAUDE_SCOPE:
            own = f"{scope}:{span.trace_id}"
        out.append(replace(message, id=message_id(own, message, seen[key])))
    return out


def agent_names(spans: Sequence[Span]) -> dict[str, str]:
    """The agent each span belongs to: its own name, else the nearest agent above it."""
    by_id = {s.span_id: s for s in spans}
    names: dict[str, str] = {}
    for span in spans:
        at: Span | None = span
        visited: set[str] = set()
        while at is not None and at.span_id not in visited:
            visited.add(at.span_id)
            if name := at.attributes.get("gen_ai.agent.name"):
                names[span.span_id] = str(name)
                break
            at = by_id.get(at.parent_span_id)
    return names
