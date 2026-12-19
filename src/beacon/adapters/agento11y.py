"""Reads the generations that Grafana's agento11y SDKs upload over HTTP, as normalised-ready `chat` spans.

The models follow `agento11y/v1/generation_ingest.proto` of https://github.com/grafana/agento11y,
Copyright Grafana Labs, licensed under the Apache License 2.0 (LICENSES/Apache-2.0.txt). Changed: only
the fields Beacon uses, written as Pydantic models of the message's JSON form.
"""

import base64
import binascii
import json
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, Any, Literal, cast

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from beacon.application.accept_generations import Rejected, Upload
from beacon.domain.spans import AttributeValue, Span, StatusCode

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_OPERATIONS = ("chat", "generate_content", "text_completion")


class _Message(BaseModel):
    """Protobuf JSON: either spelling of a name, 64-bit numbers as text, null for a default."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore", frozen=True)


def _bytes(value: object) -> object:
    if not isinstance(value, str):
        return value
    padded = value.replace("-", "+").replace("_", "/").rstrip("=")
    try:
        return base64.b64decode(padded + "=" * (-len(padded) % 4), validate=True)
    except binascii.Error as err:
        raise ValueError("not base64") from err


def _role(value: object) -> object:
    names = {1: "user", 2: "assistant", 3: "tool"}
    if isinstance(value, int):
        return names.get(value, "")
    return value.removeprefix("MESSAGE_ROLE_").lower() if isinstance(value, str) else value


def _or(default: object) -> BeforeValidator:
    return BeforeValidator(lambda value: default if value is None else value)  # pyright: ignore[reportUnknownLambdaType]


type Text = Annotated[str, _or("")]
type Count = Annotated[int, _or(0), Field(ge=0)]
type Bytes = Annotated[bytes, BeforeValidator(_bytes), _or(b"")]


class ToolCall(_Message):
    id: Text = ""
    name: Text = ""
    input_json: Bytes = b""


class ToolResult(_Message):
    tool_call_id: Text = ""
    name: Text = ""
    content: Text = ""
    content_json: Bytes = b""


class Media(_Message):
    kind: Text = ""
    url: Text = ""
    mime_type: Text = ""


class Part(_Message):
    text: str | None = None
    thinking: str | None = None
    tool_call: ToolCall | None = None
    tool_result: ToolResult | None = None
    media: Media | None = None


class Message(_Message):
    role: Annotated[Literal["user", "assistant", "tool"], BeforeValidator(_role)]
    parts: Annotated[tuple[Part, ...], _or(())] = ()


class ToolDefinition(_Message):
    name: Text = ""
    description: Text = ""
    type: Text = ""
    input_schema_json: Bytes = b""


class Model(_Message):
    provider: Text = ""
    name: str = Field(min_length=1)


class Usage(_Message):
    input_tokens: Count = 0
    output_tokens: Count = 0
    cache_read_input_tokens: Count = 0
    cache_write_input_tokens: Count = 0
    reasoning_tokens: Count = 0


class Generation(_Message):
    id: str = Field(min_length=1, max_length=512)
    conversation_id: Text = ""
    operation_name: Text = ""
    trace_id: Text = ""
    span_id: Text = ""
    model: Model
    response_id: Text = ""
    response_model: Text = ""
    system_prompt: Text = ""
    input: Annotated[tuple[Message, ...], _or(())] = ()
    output: Annotated[tuple[Message, ...], _or(())] = ()
    tools: Annotated[tuple[ToolDefinition, ...], _or(())] = ()
    usage: Annotated[Usage, _or(Usage())] = Usage()
    stop_reason: Text = ""
    started_at: AwareDatetime
    completed_at: AwareDatetime | None = None
    call_error: Text = ""
    agent_name: Text = ""
    agent_version: Text = ""
    parent_generation_ids: Annotated[tuple[str, ...], _or(())] = ()


def _json(raw: bytes) -> Any:
    """The JSON value, or its text when it is not JSON."""
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text, parse_constant=str)
    except (ValueError, RecursionError):
        return text


def _part(part: Part) -> dict[str, Any] | None:
    if part.text is not None:
        return {"type": "text", "content": part.text}
    if part.thinking is not None:
        return {"type": "reasoning", "content": part.thinking}
    if call := part.tool_call:
        arguments: object = _json(call.input_json) if call.input_json else {}
        return {"type": "tool_call", "id": call.id, "name": call.name, "arguments": arguments}
    if result := part.tool_result:
        response = result.content or (_json(result.content_json) if result.content_json else "")
        return {
            "type": "tool_call_response",
            "id": result.tool_call_id,
            "name": result.name,
            "response": response,
        }
    if media := part.media:
        return {"type": "uri", "modality": media.kind, "mime_type": media.mime_type, "uri": media.url}
    return None


def _messages(messages: tuple[Message, ...]) -> str:
    listed = [{"role": m.role, "parts": [p for part in m.parts if (p := _part(part))]} for m in messages]
    return json.dumps(listed) if listed else ""


def _tools(tools: tuple[ToolDefinition, ...]) -> str:
    listed = [
        {
            "type": tool.type or "function",
            "name": tool.name,
            "description": tool.description,
            **({"parameters": _json(tool.input_schema_json)} if tool.input_schema_json else {}),
        }
        for tool in tools
    ]
    return json.dumps(listed) if listed else ""


def _ns(moment: datetime) -> int:
    return (moment - _EPOCH) // timedelta(microseconds=1) * 1000


def _hex(value: str, digits: int) -> str:
    """A usable trace or span id, or nothing."""
    valid = re.fullmatch(rf"[0-9a-fA-F]{{{digits}}}", value) and value.strip("0")
    return value.lower() if valid else ""


def _span(generation: Generation) -> Span:
    """The model call as a convention-shaped span; the collector prices it and takes its messages out."""
    g, usage = generation, generation.usage
    operation = g.operation_name if g.operation_name in _OPERATIONS else "chat"
    system = json.dumps([{"type": "text", "content": g.system_prompt}]) if g.system_prompt else ""
    optional: dict[str, AttributeValue] = {
        "gen_ai.provider.name": g.model.provider,
        "gen_ai.conversation.id": g.conversation_id,
        "gen_ai.agent.name": g.agent_name,
        "gen_ai.agent.version": g.agent_version,
        "gen_ai.response.id": g.response_id,
        "gen_ai.response.model": g.response_model,
        "gen_ai.response.finish_reasons": [g.stop_reason] if g.stop_reason else [],
        "gen_ai.usage.input_tokens": usage.input_tokens,
        "gen_ai.usage.output_tokens": usage.output_tokens,
        "gen_ai.usage.cache_read.input_tokens": usage.cache_read_input_tokens,
        "gen_ai.usage.cache_creation.input_tokens": usage.cache_write_input_tokens,
        "gen_ai.usage.reasoning.output_tokens": usage.reasoning_tokens,
        "gen_ai.system_instructions": system,
        "gen_ai.tool.definitions": _tools(g.tools),
        "gen_ai.input.messages": _messages(g.input),
        "gen_ai.output.messages": _messages(g.output),
        # The SDK sends the provider's whole message, which can hold text: only a plain name is kept.
        "error.type": (g.call_error if re.fullmatch(r"[\w.]{1,64}", g.call_error) else "_OTHER")
        if g.call_error
        else "",
    }
    start = _ns(g.started_at)
    return Span(
        trace_id=_hex(g.trace_id, 32),
        span_id=_hex(g.span_id, 16) or sha256(f"span {g.id}".encode()).hexdigest()[:16],
        parent_span_id="",
        name=f"{operation} {g.model.name}",
        scope="agento11y",
        start_ns=start,
        end_ns=max(start, _ns(g.completed_at)) if g.completed_at else start,
        attributes={
            "gen_ai.operation.name": operation,
            "gen_ai.request.model": g.model.name,
            "agento11y.sdk.name": "http",
            "agento11y.generation.id": g.id,
            **{key: value for key, value in optional.items() if value},
        },
        resource={"service.name": g.agent_name or "agento11y"},
        status=StatusCode.ERROR if g.call_error else StatusCode.UNSET,
        kind=3,
    )


def read_generation(raw: object) -> Upload | Rejected:
    try:
        generation = Generation.model_validate(raw)
    except ValidationError as err:
        first = err.errors(include_input=False, include_url=False)[0]
        where = ".".join(str(part) for part in first["loc"])
        given = cast("dict[str, object]", raw).get("id") if isinstance(raw, dict) else None
        return Rejected(str(given or "")[:512], f"{where}: {first['msg']}" if where else first["msg"])
    return Upload(generation.id, generation.parent_generation_ids, _span(generation))
