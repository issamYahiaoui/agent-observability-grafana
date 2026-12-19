"""End to end: Grafana's agento11y SDK, unmodified, uploads a conversation over HTTP to `beacon serve`.

Needs BEACON_AGENTO11Y_TOKEN, the same one the stack was started with.
"""

import os
import subprocess
import sys
import time
import uuid
from typing import Any

import httpx
import pytest

from tests.e2e.test_content import TEMPO, content_of, eventually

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
    assert eventually(lambda: "It is sunny in Lisbon." in content_of(trace["traceID"]))


def test_a_wrong_token_is_refused() -> None:
    refused = _upload("wrong")
    assert refused.returncode != 0
    assert "401" in refused.stderr


def test_the_same_generation_is_stored_once() -> None:
    conversation, question = f"twice-{uuid.uuid4().hex}", f"Once? {uuid.uuid4().hex}"
    generation = {
        "id": f"gen_{uuid.uuid4().hex}",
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
    trace_id = _traces(conversation)[0]["traceID"]
    assert eventually(lambda: question in content_of(trace_id))
    time.sleep(3)  # time for a second copy to show up
    assert _traces(conversation)[0]["spanSets"][0]["matched"] == 1
    assert content_of(trace_id) == question
