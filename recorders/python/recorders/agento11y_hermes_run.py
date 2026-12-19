"""Record one turn of Grafana's agento11y plugin for Hermes Agent, in its OpenTelemetry export mode.

The plugin is the real one. Hermes itself is not started: this script fires the plugin hooks of one
invented turn, with the arguments Hermes passes them (a model call, a tool call, a second model call).
Hermes puts no span around a turn, so every step is a trace of its own.
"""

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from opentelemetry import trace

from recorders.otlp import recording

MODEL = "claude-sonnet-4-5"
QUESTION = {"role": "user", "content": "What does notes.txt say?"}
ASKS = {
    "role": "assistant",
    "content": "",
    "tool_calls": [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "read_file", "arguments": '{"path": "notes.txt"}'},
        }
    ],
}
SAYS = {"role": "tool", "tool_call_id": "call_1", "name": "read_file", "content": "ship on Friday"}
BODY = {
    "model": MODEL,
    "max_tokens": 1024,
    "system": [{"type": "text", "text": "You answer questions about the user's notes."}],
    "tools": [{"name": "read_file", "description": "Read a file", "input_schema": {"type": "object"}}],
}
SESSION = {"task_id": "task-1", "turn_id": "turn-1", "session_id": "notes-1"}


class Host:
    """The one method of Hermes' plugin context that the plugin calls."""

    def __init__(self) -> None:
        self.hooks: dict[str, Callable[..., Any]] = {}

    def register_hook(self, name: str, hook: Callable[..., Any]) -> None:
        self.hooks[name] = hook


def _model_call(
    host: Host, n: int, history: list[dict[str, Any]], reply: dict[str, Any], stop: str, usage: dict[str, int]
) -> None:
    call = {
        **SESSION,
        "api_request_id": f"req-{n}",
        "model": MODEL,
        "provider": "anthropic",
        "api_call_count": n,
    }
    host.hooks["pre_api_request"](
        **call,
        user_message=QUESTION["content"],
        conversation_history=history,
        platform="cli",
        message_count=len(history),
        tool_count=1,
        request={"method": "POST", "body": {**BODY, "messages": history}},
    )
    host.hooks["post_api_request"](
        **call,
        api_duration=0.4,
        finish_reason=stop,
        response_model=MODEL,
        usage=usage,
        assistant_message=reply,
        assistant_content_chars=len(reply["content"]),
        assistant_tool_call_count=len(reply.get("tool_calls", [])),
    )


def main(out: Path) -> None:
    os.environ |= {
        "AGENTO11Y_PROTOCOL": "otel",
        "AGENTO11Y_ENABLE_EXPERIMENTAL_FEATURES": "true",
        "AGENTO11Y_AUTH_TOKEN": "unused",  # the plugin stays off without one, though nothing is uploaded
        "AGENTO11Y_CONTENT_CAPTURE_MODE": "full",
        "AGENTO11Y_REDACT_INPUT_MESSAGES": "false",
    }
    from agento11y_hermes import register

    with recording("hermes", out) as provider:
        trace.set_tracer_provider(provider)
        host = Host()
        register(host)
        first = {"input_tokens": 420, "output_tokens": 32}
        _model_call(host, 1, [QUESTION], ASKS, "tool_calls", first)
        host.hooks["post_tool_call"](
            **SESSION,
            tool_name="read_file",
            tool_call_id="call_1",
            args={"path": "notes.txt"},
            result="ship on Friday",
            status="ok",
            duration_ms=12,
        )
        answer = {"role": "assistant", "content": "It says to ship on Friday."}
        second = {"input_tokens": 470, "output_tokens": 11}
        _model_call(host, 2, [QUESTION, ASKS, SAYS], answer, "stop", second)
        host.hooks["on_session_end"](**SESSION)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
