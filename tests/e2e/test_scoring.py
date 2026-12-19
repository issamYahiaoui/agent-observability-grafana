"""End to end: `beacon serve` scores finished runs with a judge model, against the real Loki and collector.

The service runs in this process, so that it can be pointed at a fake judge and restarted.
"""

import json
import os
import threading
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import httpx
import pytest
import uvicorn
from pydantic import HttpUrl

from beacon.adapters.judge import MAX_OUTPUT_TOKENS
from beacon.adapters.loki import LokiLogStore
from beacon.adapters.otlp_json import encode_traces
from beacon.application.score_runs import BUDGET_SERVICE
from beacon.config import RuleSettings, ScoreSettings, ServeSettings
from beacon.serve import build_app
from tests.e2e.test_content import GRAFANA, LOKI, OTLP, eventually
from tests.factories import agent, chat

pytestmark = pytest.mark.skipif(os.environ.get("BEACON_STACK") != "1", reason="set BEACON_STACK=1")


class Judge(BaseHTTPRequestHandler):
    """Counts 100 tokens for each call."""

    asked: list[str]

    def do_POST(self) -> None:
        self.asked.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
        content = {"answers": [{"key": "answers_question", "value": False, "reason": "It asks back."}]}
        usage = {"prompt_tokens": 90, "completion_tokens": 10}
        body = json.dumps({"choices": [{"message": {"content": json.dumps(content)}}], "usage": usage})
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, format: str, *args: Any) -> None: ...


@contextmanager
def _judge() -> Generator[tuple[str, list[str]]]:
    asked: list[str] = []
    server = HTTPServer(("127.0.0.1", 0), type("FakeJudge", (Judge,), {"asked": asked}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", asked
    server.shutdown()


@contextmanager
def _serve(score: ScoreSettings) -> Generator[str]:
    settings = ServeSettings(loki_url=HttpUrl(LOKI), capture_content=True)
    config = uvicorn.Config(build_app(settings, RuleSettings(), score=score), port=0, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    assert eventually(lambda: server.started, timeout=10)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=15)


def _send(url: str, question: str) -> str:
    trace_id, now = uuid.uuid4().hex, time.time_ns()

    def said(role: str, text: str) -> str:
        return json.dumps([{"role": role, "parts": [{"type": "text", "content": text}]}])

    messages: dict[str, Any] = {
        "gen_ai.input.messages": said("user", question),
        "gen_ai.output.messages": said("assistant", "Which city?"),
    }
    run = [
        s.with_changes(trace_id=trace_id, start_ns=now - 10**9, end_ns=now)
        for s in (agent(), chat(extra=messages))
    ]
    hexed = [
        s.with_changes(span_id=f"{i + 1:016x}", parent_span_id="" if i == 0 else f"{1:016x}")
        for i, s in enumerate(run)
    ]
    httpx.post(f"{url}/v1/traces", json=encode_traces(hexed), timeout=30).raise_for_status()
    return trace_id


def _scores(trace_id: str) -> list[dict[str, str]]:
    query = f'{{service_name="beacon-scores"}} | trace_id="{trace_id}"'
    r = httpx.get(f"{LOKI}/loki/api/v1/query_range", params={"query": query, "since": "1h"}, timeout=30)
    return [s["stream"] for s in r.raise_for_status().json()["data"]["result"]]


def test_runs_are_scored_until_the_budget_is_used_also_after_a_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BEACON_OTLP_ENDPOINT", OTLP)
    midnight = time.time_ns() // (86_400 * 10**9) * 86_400 * 10**9
    book = LokiLogStore(LOKI)

    def spent() -> int:
        return book.tokens_since(BUDGET_SERVICE, midnight, time.time_ns())

    with _judge() as (judge_url, asked):
        before = spent()

        def settings(limit: int) -> ScoreSettings:
            return ScoreSettings(
                rate=1, base_url=HttpUrl(judge_url), model="fake-judge", daily_tokens=before + limit
            )

        question = f"Weather? {uuid.uuid4().hex}"
        with _serve(settings(MAX_OUTPUT_TOKENS + 5_000)) as url:
            trace_id = _send(url, question)
            assert eventually(lambda: len(_scores(trace_id)) == 1)
        (score,) = _scores(trace_id)
        assert score["gen_ai_evaluation_name"] == "answers_question"
        assert score["gen_ai_evaluation_score_value"] == "0"
        assert score["gen_ai_evaluation_explanation"] == "It asks back."
        assert score["beacon_evaluation_model"] == "fake-judge"
        assert len(asked) == 1
        assert question in asked[0]
        assert spent() - before == 100, "the booking was corrected to what the judge counted"

        # Enough for the same call on its own, but not after the 100 tokens spent before the restart.
        with _serve(settings(len(asked[0].encode()) + MAX_OUTPUT_TOKENS + 50)) as url:
            late = _send(url, question)
            time.sleep(15)
            assert _scores(late) == []
        assert len(asked) == 1
        assert spent() - before == 100

    # The evaluation dashboard charts this metric.
    def charted() -> bool:
        query = 'beacon_evaluation_score_count{gen_ai_evaluation_name="answers_question"}'
        proxy = f"{GRAFANA}/api/datasources/proxy/uid/prometheus/api/v1/query"
        return bool(httpx.get(proxy, params={"query": query}, timeout=10).json()["data"]["result"])

    assert eventually(charted, timeout=90)
