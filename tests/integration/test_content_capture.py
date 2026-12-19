"""Message text: where it goes with capture on, and that it goes nowhere with capture off.

Every recording was made with its SDK's own content switch on, against fake models and invented
text, so the raw telemetry holds prompts, replies and tool payloads to look for.
"""

import json
import os
import time
from collections.abc import Iterator
from typing import Any

import pytest

from beacon.adapters.collector import CollectorNormaliser
from beacon.adapters.fixture_files import FixtureDirectory
from beacon.domain.content_log import content_lines
from beacon.domain.spans import Span
from tests.conftest import ROOT

pytestmark = pytest.mark.collector
#: claude-agent-sdk-tool-error was recorded by a newer CLI with its content switches off.
FIXTURES = sorted(
    p.name
    for p in (ROOT / "fixtures").iterdir()
    if (p / "fixture.json").exists() and p.name != "claude-agent-sdk-tool-error"
)
#: Invented phrases that are in the prompts, replies, tool arguments or tool results.
PHRASES = ("lisbon", "sunny", "museum", "friday", "notes.txt", "answer weather", "you answer questions")


@pytest.fixture(scope="module")
def capturing() -> Iterator[CollectorNormaliser]:
    with CollectorNormaliser(env={"BEACON_CAPTURE_CONTENT": "true"}) as running:
        yield running


def _found(anything: object) -> list[str]:
    text = json.dumps(anything).lower()
    return [p for p in PHRASES if p in text]


def _both_branches(collector: CollectorNormaliser, payload: dict[str, Any]) -> tuple[list[Span], list[Span]]:
    stored = collector.normalise(payload)
    ids = {s.trace_id for s in stored}
    deadline = time.monotonic() + 10
    while len(served := collector.served_spans(ids)) < len(stored) and time.monotonic() < deadline:
        time.sleep(0.1)
    return stored, served


def _payload(fixtures: FixtureDirectory, name: str) -> dict[str, Any]:
    return next(f.payload for f in fixtures.all() if f.name == name)


@pytest.mark.parametrize("name", FIXTURES)
def test_with_capture_off_no_text_leaves_the_collector(
    name: str, collector: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    payload = _payload(fixtures, name)
    assert _found(payload), "the recording holds none of the phrases, so this test would prove nothing"
    stored, served = _both_branches(collector, payload)
    assert len(served) == len(stored)
    assert _found([dict(s.attributes) for s in (*stored, *served)]) == []
    assert list(content_lines(served)) == []
    for signal in ("traces.jsonl", "serve.jsonl", "metrics.jsonl", "logs.jsonl"):
        assert _found(collector.raw_output(signal)) == [], signal


@pytest.mark.parametrize("name", FIXTURES)
def test_with_capture_on_messages_reach_only_the_serve_branch(
    name: str, capturing: CollectorNormaliser, fixtures: FixtureDirectory
) -> None:
    stored, served = _both_branches(capturing, _payload(fixtures, name))
    assert _found([dict(s.attributes) for s in stored]) == []
    assert _found(capturing.raw_output("traces.jsonl")) == []
    lines = [{**json.loads(line.body), "agent": line.fields["agent"]} for line in content_lines(served)]
    golden = ROOT / "fixtures" / name / "messages.json"
    if os.environ.get("BEACON_UPDATE_GOLDENS"):
        golden.write_text(json.dumps(lines, indent=2, ensure_ascii=False) + "\n")
    assert lines == json.loads(golden.read_text())
    assert {"user", "assistant"} <= {line["role"] for line in lines}


def test_claude_code_tool_output_event_is_a_tool_result(capturing: CollectorNormaliser) -> None:
    """Without detailed beta tracing, Claude Code puts a tool's output on a span event."""
    now = time.time_ns()
    attributes = {"span.type": "tool", "tool_name": "Bash", "full_command": "cat notes.txt"}
    span = {
        "traceId": "7c" * 16,
        "spanId": "7c" * 8,
        "name": "claude_code.tool",
        "startTimeUnixNano": str(now),
        "endTimeUnixNano": str(now + 1000),
        "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attributes.items()],
        "events": [
            {
                "name": "tool.output",
                "timeUnixNano": str(now),
                "attributes": [{"key": "output", "value": {"stringValue": "ship on Friday"}}],
            }
        ],
    }
    scope = {"scope": {"name": "com.anthropic.claude_code.tracing"}, "spans": [span]}
    _, served = _both_branches(capturing, {"resourceSpans": [{"resource": {}, "scopeSpans": [scope]}]})
    bodies = [json.loads(line.body) for line in content_lines(served)]
    assert [(b["kind"], b["content"]) for b in bodies] == [
        ("tool_call", "cat notes.txt"),
        ("tool_result", "ship on Friday"),
    ]
    assert _found(capturing.raw_output("traces.jsonl")) == []


def test_claude_code_log_events_lose_their_text_with_capture_off(collector: CollectorNormaliser) -> None:
    attributes = {"event.name": "user_prompt", "prompt": "What is in notes.txt?", "prompt_length": "21"}
    record = {
        "timeUnixNano": str(time.time_ns()),
        "body": {"stringValue": "claude_code.user_prompt"},
        "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attributes.items()],
    }
    scope = {"scope": {"name": "com.anthropic.claude_code.events"}, "logRecords": [record]}
    collector.post("/v1/logs", {"resourceLogs": [{"resource": {}, "scopeLogs": [scope]}]})
    deadline = time.monotonic() + 10
    while "user_prompt" not in collector.raw_output("logs.jsonl") and time.monotonic() < deadline:
        time.sleep(0.1)
    assert "user_prompt" in collector.raw_output("logs.jsonl")
    assert _found(collector.raw_output("logs.jsonl")) == []
