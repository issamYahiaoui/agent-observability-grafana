"""The agento11y HTTP upload: what the SDK sends, what comes back, and what is refused."""

# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
import base64
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from agento11y.models import (
    Generation,
    Message,
    MessageRole,
    ModelRef,
    TokenUsage,
    ToolCall,
    ToolDefinition,
    ToolResult,
    tool_call_part,
    tool_result_part,
    user_text_message,
)
from agento11y.proto_mapping import generation_to_proto_json
from fastapi.testclient import TestClient

from beacon.api.app import create_app, has_token
from beacon.application.accept_generations import AcceptGenerations
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.messages import messages_of
from beacon.domain.spans import Attributes, Span

PATH = "/api/v1/generations:export"
TOKEN = "let-me-in"
BEARER = {"Authorization": f"Bearer {TOKEN}"}


class Sink:
    def __init__(self) -> None:
        self.spans: list[Span] = []
        self.down = False

    def send_traces(self, spans: Sequence[Span]) -> None:
        if self.down:
            raise httpx.ConnectError("refused")
        self.spans += spans

    def send_evaluations(self, results: Sequence[EvaluationResult], resource: Attributes) -> None: ...


@pytest.fixture
def sink() -> Sink:
    return Sink()


@pytest.fixture
def client(sink: Sink) -> TestClient:
    return TestClient(_app(sink, TOKEN))


def _app(sink: Sink, token: str) -> Any:
    accept = AcceptGenerations(sink).accept
    return create_app(
        lambda _: None, lambda: True, max_body_bytes=20_000, accept_generations=accept, upload_token=token
    )


def _generation(**changes: Any) -> dict[str, Any]:
    return {
        "id": "gen_1",
        "conversation_id": "c1",
        "model": {"provider": "openai", "name": "gpt-4o-mini"},
        "started_at": "2026-12-19T10:00:00.5Z",
        "completed_at": "2026-12-19T10:00:02Z",
        **changes,
    }


def _post(client: TestClient, *generations: object) -> list[dict[str, Any]]:
    r = client.post(PATH, json={"generations": generations}, headers=BEARER)
    assert r.status_code == 200, r.text
    return r.json()["results"]


def test_what_the_sdk_encodes_becomes_a_chat_span(client: TestClient, sink: Sink) -> None:
    call = ToolCall(id="call_1", name="search", input_json=b'{"q":"\xc3\xa9"}')
    result = ToolResult(tool_call_id="call_1", name="search", content_json=b'{"hits":2}', is_error=False)
    sent = Generation(
        id="gen_1",
        conversation_id="c1",
        agent_name="finder",
        agent_version="2",
        operation_name="generateText",
        model=ModelRef(provider="openai", name="gpt-4o-mini"),
        system_prompt="Find things.",
        input=[user_text_message("Find é")],
        output=[
            Message(role=MessageRole.ASSISTANT, parts=[tool_call_part(call)]),
            Message(role=MessageRole.TOOL, parts=[tool_result_part(result)]),
        ],
        tools=[ToolDefinition(name="search", description="Search", input_schema_json=b'{"type":"object"}')],
        usage=TokenUsage(input_tokens=120, output_tokens=18, cache_read_input_tokens=96),
        stop_reason="stop",
        started_at=datetime(2026, 12, 19, 10, 0, 0, 123456, tzinfo=UTC),
        completed_at=datetime(2026, 12, 19, 10, 0, 1, tzinfo=UTC),
    )
    assert _post(client, generation_to_proto_json(sent)) == [
        {"generation_id": "gen_1", "accepted": True, "error": ""}
    ]
    (span,) = sink.spans
    assert span.name == "chat gpt-4o-mini"
    assert span.start_ns % 10**9 == 123_456_000
    assert span.duration_s == pytest.approx(0.876544)
    assert span.attributes["gen_ai.usage.input_tokens"] == 120
    assert span.attributes["gen_ai.usage.cache_read.input_tokens"] == 96
    assert span.attributes["gen_ai.agent.version"] == "2"
    assert not span.failed
    said = {(m.kind, m.direction): m for m in messages_of(span)}
    assert said["system", "input"].content == "Find things."
    assert said["message", "input"].content == "Find é"
    assert json.loads(said["tool_call", "output"].content) == {"q": "é"}
    assert json.loads(said["tool_result", "output"].content) == {"hits": 2}
    assert json.loads(str(span.attributes["gen_ai.tool.definitions"]))[0]["parameters"] == {"type": "object"}


def test_the_same_generation_is_sent_on_once(client: TestClient, sink: Sink) -> None:
    assert _post(client, _generation(), _generation()) == _post(client, _generation()) * 2
    assert len(sink.spans) == 1


def test_a_batch_the_collector_refused_can_be_sent_again(client: TestClient, sink: Sink) -> None:
    sink.down = True
    assert client.post(PATH, json={"generations": [_generation()]}, headers=BEARER).status_code == 503
    sink.down = False
    assert _post(client, _generation())[0]["accepted"]
    assert len(sink.spans) == 1


def test_ids_survive_a_restart_and_a_turn_is_one_trace() -> None:
    first, second = Sink(), Sink()
    follows = _generation(id="gen_2", parent_generation_ids=["gen_1"])
    _post(TestClient(_app(first, TOKEN)), _generation(), follows)
    _post(TestClient(_app(second, TOKEN)), _generation(id="gen_2", parentGenerationIds=["gen_1"]))
    assert len({s.trace_id for s in first.spans}) == 1
    assert len({s.span_id for s in first.spans}) == 2
    assert second.spans[0].trace_id == first.spans[1].trace_id
    assert second.spans[0].span_id == first.spans[1].span_id


def test_the_apps_own_trace_is_kept(client: TestClient, sink: Sink) -> None:
    _post(client, _generation(trace_id="AB" * 16, span_id="cd" * 8), _generation(id="g2", trace_id="0" * 32))
    assert (sink.spans[0].trace_id, sink.spans[0].span_id) == ("ab" * 16, "cd" * 8)
    assert sink.spans[1].trace_id.strip("0")


def test_one_bad_generation_does_not_sink_the_batch(client: TestClient, sink: Sink) -> None:
    bad = [
        _generation(id="no-model", model={"provider": "openai"}),
        _generation(id="bad-time", started_at="yesterday"),
        _generation(
            id="bad-bytes",
            output=[{"role": "MESSAGE_ROLE_ASSISTANT", "parts": [{"tool_call": {"input_json": "%%"}}]}],
        ),
        "not an object",
    ]
    results = _post_raw(client, [*bad, _generation(id="good")])
    assert [r["accepted"] for r in results] == [False] * 4 + [True]
    assert [r["generation_id"] for r in results] == [
        "no-model",
        "bad-time",
        "bad-bytes",
        "",
        "good",
    ]
    assert results[0]["error"] == "model.name: Field required"
    assert all(r["error"] for r in results[:4])
    assert len(sink.spans) == 1


def test_half_an_emoji_is_replaced_not_refused(client: TestClient, sink: Sink) -> None:
    cut = {"role": "MESSAGE_ROLE_USER", "parts": [{"text": "cut \ud83d"}]}
    (result,) = _post_raw(client, [_generation(id="\ud83d", agent_name="a \ud83d", input=[cut])])
    assert result == {"generation_id": "?", "accepted": True, "error": ""}
    assert sink.spans[0].attributes["gen_ai.agent.name"] == "a ?"
    assert messages_of(sink.spans[0])[0].content == "cut ?"


def _post_raw(client: TestClient, generations: list[object]) -> list[dict[str, Any]]:
    """Escaped by `json.dumps`, so that a lone surrogate gets through."""
    body = json.dumps({"generations": generations})
    r = client.post(PATH, content=body, headers=BEARER)
    assert r.status_code == 200, r.text
    return r.json()["results"]


def test_a_providers_error_text_is_not_kept(client: TestClient, sink: Sink) -> None:
    _post(
        client,
        _generation(call_error="400: the prompt 'my secret' was refused"),
        _generation(id="b", call_error="timeout"),
    )
    assert [s.attributes["error.type"] for s in sink.spans] == ["_OTHER", "timeout"]
    assert all(s.failed for s in sink.spans)


@pytest.mark.parametrize(
    "header",
    [
        "",
        "Bearer",
        "Bearer wrong",
        "Bearer lét-me-in",
        TOKEN,
        "Basic !!",
        "Basic " + base64.b64encode(b"u:no").decode(),
    ],
)
def test_a_missing_or_wrong_token_is_refused(client: TestClient, sink: Sink, header: str) -> None:
    r = client.post(PATH, json={"generations": [_generation()]}, headers={"Authorization": header.encode()})
    assert r.status_code == 401
    assert sink.spans == []


def test_basic_auth_takes_any_user_name() -> None:
    assert has_token("Basic " + base64.b64encode(f"42:{TOKEN}".encode()).decode(), TOKEN)


def test_it_is_off_without_a_token(sink: Sink) -> None:
    headers = {"Authorization": "Bearer "}
    assert TestClient(_app(sink, "")).post(PATH, json={}, headers=headers).status_code == 404


@pytest.mark.parametrize(
    ("body", "status"),
    [(b"x" * 20_001, 413), (b"{", 400), (b"[]", 400), (b'{"generations": 1}', 400), (b"[" * 15_000, 400)],
)
def test_bodies_that_are_too_large_or_not_an_upload_are_refused(
    client: TestClient, body: bytes, status: int
) -> None:
    assert client.post(PATH, content=body, headers=BEARER).status_code == status
