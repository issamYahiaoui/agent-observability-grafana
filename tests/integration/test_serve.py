"""`beacon serve`: OTLP in, Loki push requests out, against a fake Loki."""

import json
import threading
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import uvicorn

from beacon.adapters.loki import LokiLogStore
from beacon.adapters.otlp_json import encode_traces
from beacon.api.app import create_app
from beacon.application.ports import LogStoreError
from beacon.application.record_content import RecordContent
from beacon.domain.spans import AttributeValue, Span
from tests.factories import agent, chat, tool


class FakeLoki:
    def __init__(self) -> None:
        self.status = 204
        self.pushes: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ready":
            return httpx.Response(200 if self.status < 500 else 503)
        assert request.url.path == "/loki/api/v1/push"
        if self.status < 300:
            self.pushes.append(json.loads(request.content))
        return httpx.Response(self.status, text="" if self.status < 300 else "rate limited")

    def entries(self) -> list[list[Any]]:
        return [v for p in self.pushes for s in p["streams"] for v in s["values"]]


@pytest.fixture
def loki() -> FakeLoki:
    return FakeLoki()


@pytest.fixture
def api(loki: FakeLoki) -> Iterator[httpx.Client]:
    store = LokiLogStore("http://loki:3100/", client=httpx.Client(transport=httpx.MockTransport(loki)))
    content = RecordContent(store)

    def handle(spans: list[Span]) -> None:
        content.record(spans)

    app = create_app(handle, store.ready, max_body_bytes=100_000)
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    with httpx.Client(base_url=f"http://127.0.0.1:{port}") as client:
        yield client
    server.should_exit = True
    thread.join(timeout=5)


def _run() -> dict[str, Any]:
    asked = json.dumps([{"role": "user", "parts": [{"type": "text", "content": "Weather in Lisbon?"}]}])
    said: dict[str, AttributeValue] = {
        "gen_ai.tool.call.arguments": '{"city":"Lisbon"}',
        "gen_ai.tool.call.result": "Sunny",
    }
    return encode_traces([agent(), chat(extra={"gen_ai.input.messages": asked}), tool(extra=said)])


def test_messages_are_written_once_with_the_run_they_belong_to(api: httpx.Client, loki: FakeLoki) -> None:
    assert api.post("/v1/traces", json=_run()).status_code == 200
    (push,) = loki.pushes
    assert push["streams"][0]["stream"] == {"service_name": "beacon-content"}
    contents = {json.loads(body)["content"] for _, body, _ in loki.entries()}
    assert contents == {"Weather in Lisbon?", '{"city":"Lisbon"}', "Sunny"}
    for _, _, fields in loki.entries():
        assert fields["trace_id"] == agent().trace_id
        assert fields["agent"] == agent().attributes["gen_ai.agent.name"]
    assert api.post("/v1/traces", json=_run()).status_code == 200
    assert len(loki.pushes) == 1, "a resent batch writes nothing new"


def test_the_same_question_in_a_later_run_is_kept_without_its_history(
    api: httpx.Client, loki: FakeLoki
) -> None:
    said = json.dumps([{"role": "user", "parts": [{"type": "text", "content": "Any news?"}]}])
    reply = json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": "No."}]}])
    extra: dict[str, AttributeValue] = {
        "gen_ai.conversation.id": "c1",
        "gen_ai.input.messages": said,
        "gen_ai.output.messages": reply,
    }
    for trace in ("1" * 32, "2" * 32, "2" * 32):
        run = encode_traces([chat(extra=extra).with_changes(trace_id=trace)])
        assert api.post("/v1/traces", json=run).status_code == 200
    written = [(fields["trace_id"][0], json.loads(body)["content"]) for _, body, fields in loki.entries()]
    assert written == [("1", "Any news?"), ("1", "No."), ("2", "Any news?"), ("2", "No.")]
    assert len({fields["id"] for _, _, fields in loki.entries()}) == 4
    assert all(json.loads(body)["id"] == fields["id"] for _, body, fields in loki.entries())


@pytest.mark.parametrize("status", [429, 500, 503])
def test_an_outage_asks_the_collector_to_send_again(api: httpx.Client, loki: FakeLoki, status: int) -> None:
    loki.status = status
    refused = api.post("/v1/traces", json=_run())
    assert refused.status_code == 503
    assert "Lisbon" not in refused.text
    loki.status = 204
    assert api.post("/v1/traces", json=_run()).status_code == 200
    assert len(loki.entries()) == 3, "nothing was marked as written while Loki was down"


def test_lines_loki_will_never_take_are_dropped(api: httpx.Client, loki: FakeLoki) -> None:
    loki.status = 400
    assert api.post("/v1/traces", json=_run()).status_code == 200


def test_bad_requests_are_refused(api: httpx.Client) -> None:
    assert (
        api.post(
            "/v1/traces", content=b"\x0a", headers={"content-type": "application/x-protobuf"}
        ).status_code
        == 415
    )
    for body in ("{", "[]", '{"resourceSpans": 3}'):
        assert (
            api.post("/v1/traces", content=body, headers={"content-type": "application/json"}).status_code
            == 400
        )
    big = api.post("/v1/traces", content=b" " * 100_001, headers={"content-type": "application/json"})
    assert big.status_code == 413


def test_readiness_follows_loki(api: httpx.Client, loki: FakeLoki) -> None:
    assert api.get("/readyz").status_code == 200
    loki.status = 503
    assert api.get("/readyz").status_code == 503
    assert api.get("/healthz").status_code == 200


def test_readiness_behind_a_gateway_that_passes_on_only_the_api() -> None:
    def gateway(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200 if request.url.path == "/loki/api/v1/labels" else 404)

    assert LokiLogStore("http://gw", client=httpx.Client(transport=httpx.MockTransport(gateway))).ready()


def test_an_unreachable_loki_can_be_retried() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    store = LokiLogStore("http://loki", client=httpx.Client(transport=httpx.MockTransport(refuse)))
    with pytest.raises(LogStoreError) as err:
        RecordContent(store).record([tool(extra={"gen_ai.tool.call.result": "x"})])
    assert err.value.retry
    assert not store.ready()
