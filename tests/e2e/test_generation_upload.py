"""End to end: Grafana's agento11y SDK, unmodified, uploads a conversation over HTTP to `beacon serve`.

Needs BEACON_AGENTO11Y_TOKEN, the same one the stack was started with.
"""

import json
import os
import subprocess
import sys
import time
import uuid
from hashlib import sha256
from typing import Any

import httpx
import pytest

from tests.e2e.test_content import GRAFANA, TEMPO, content_of, eventually
from tests.e2e.test_stack import DASHBOARDS

TOKEN = os.environ.get("BEACON_AGENTO11Y_TOKEN", "")
SERVE = os.environ.get("BEACON_SERVE_URL", "http://localhost:4320")
pytestmark = pytest.mark.skipif(
    os.environ.get("BEACON_STACK") != "1" or not TOKEN, reason="set BEACON_STACK=1 and BEACON_AGENTO11Y_TOKEN"
)


def _upload(token: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "examples/agento11y-upload/upload.py"],
        env={**os.environ, "BEACON_AGENTO11Y_TOKEN": token, "BEACON_SERVE_URL": SERVE},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def _traces(conversation: str) -> list[dict[str, Any]]:
    query = f'{{ span.gen_ai.conversation.id = "{conversation}" }}'
    now = int(time.time())
    params: dict[str, str | int] = {"q": query, "start": now - 900, "end": now + 60, "spss": 10}
    return httpx.get(f"{TEMPO}/api/search", params=params, timeout=10).json().get("traces", [])


def test_the_sdk_uploads_a_conversation() -> None:
    sent = _upload(TOKEN)
    assert sent.returncode == 0, sent.stderr
    conversation = sent.stdout.strip()
    assert eventually(lambda: len(_traces(conversation)) == 1), "both calls are one run"
    (trace,) = _traces(conversation)
    assert trace["spanSets"][0]["matched"] == 2
    assert eventually(lambda: "It is sunny in Lisbon." in content_of(trace["traceID"].zfill(32)))


def test_a_wrong_token_is_refused() -> None:
    refused = _upload("wrong")
    assert refused.returncode != 0
    assert "401" in refused.stderr


def _id_whose_trace_starts_with_zero() -> str:
    """Tempo's search returns such a trace id without the zero; Loki has all 32 digits."""
    while True:
        generation_id = f"gen_{uuid.uuid4().hex}"
        if sha256(f"trace {generation_id}".encode()).hexdigest().startswith("0"):
            return generation_id


def _run_dashboard_logs(trace_id: str) -> list[Any]:
    """What the run dashboard's log panel finds when a link opens it with this id."""
    board = json.loads((DASHBOARDS / "run-drilldown.json").read_text())
    (panel,) = [p for p in board["panels"] if p["type"] == "logs"]
    r = httpx.get(
        f"{GRAFANA}/api/datasources/proxy/uid/loki/loki/api/v1/query_range",
        params={"query": panel["targets"][0]["expr"].replace("$trace_id", trace_id)},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["data"]["result"]


def test_the_same_generation_is_stored_once() -> None:
    conversation, question = f"twice-{uuid.uuid4().hex}", f"Once? {uuid.uuid4().hex}"
    generation = {
        "id": _id_whose_trace_starts_with_zero(),
        "conversation_id": conversation,
        "model": {"provider": "openai", "name": "gpt-4o-mini"},
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "input": [{"role": "MESSAGE_ROLE_USER", "parts": [{"text": question}]}],
    }
    for _ in range(2):
        r = httpx.post(
            f"{SERVE}/api/v1/generations:export",
            json={"generations": [generation]},
            headers={"Authorization": f"Bearer {TOKEN}"},
            timeout=10,
        )
        assert r.json() == {"results": [{"generation_id": generation["id"], "accepted": True, "error": ""}]}
    assert eventually(lambda: len(_traces(conversation)) == 1)
    from_search = _traces(conversation)[0]["traceID"]
    trace_id = from_search.zfill(32)
    assert len(from_search) < 32
    assert eventually(lambda: question in content_of(trace_id))
    time.sleep(3)  # time for a second copy to show up
    assert _traces(conversation)[0]["spanSets"][0]["matched"] == 1
    assert content_of(trace_id) == question
    assert _run_dashboard_logs(from_search), "the dashboard's links carry the short id"
