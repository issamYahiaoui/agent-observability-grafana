"""Record one headless Claude Code turn (the runtime behind the Claude Agent SDK) with a tool call.

With `--fail-tool`, the scripted model asks to read a file that does not exist, so the recording
holds a failed tool execution.

With `--metrics`, beta tracing stays off and the recording holds what most Claude Code users
export instead: the `claude_code.*` metrics and the `claude_code.*` events (logs). The output
path is then a directory that receives `metrics.json` and `logs.json`.

A scripted Anthropic Messages endpoint stands in for the API, and a small OTLP/HTTP JSON
receiver captures what Claude Code exports with its beta tracing switched on. No API key and
no network access are needed; the CLI runs with a throwaway HOME so no account data leaks in.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

MODEL = "claude-sonnet-4-5"
_SCRUB = {"user.email", "user.id", "user.account_uuid", "user.account_id", "organization.id",
          "host.name", "host.arch", "os.version", "terminal.type", "session.id", "ccr.session.id",
          "vcs.repository.url.full", "vcs.owner.name", "vcs.repository.name", "vcs.provider.name",
          # Claude Code's own text and the recording machine's environment, not the invented conversation
          "system_prompt_preview", "system_reminders"}
#: The throwaway folder the CLI runs in, as macOS and Linux spell it.
_WORK_DIR = re.compile(r"(/private)?/(var/folders|tmp)/[^\s\"\\\\]*?/work")


def _sse(events: list[tuple[str, dict[str, Any]]]) -> bytes:
    return b"".join(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode() for name, data in events)


def _message(n: int, block: dict[str, Any], delta: dict[str, Any], stop: str, usage: dict[str, int]) -> bytes:
    start = {"id": f"msg_{n}", "type": "message", "role": "assistant", "model": MODEL, "content": [],
             "stop_reason": None, "usage": {"input_tokens": usage["input_tokens"], "output_tokens": 1,
                                            "cache_read_input_tokens": usage["cache_read_input_tokens"],
                                            "cache_creation_input_tokens": 0}}
    return _sse([
        ("message_start", {"type": "message_start", "message": start}),
        ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": block}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop},
                           "usage": {"output_tokens": usage["output_tokens"]}}),
        ("message_stop", {"type": "message_stop"}),
    ])


class FakeMessages(BaseHTTPRequestHandler):
    """Asks for one Read call while no tool result is in the conversation, then answers."""

    target = ""
    count = 0

    def log_message(self, *_: object) -> None:
        return

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if not self.path.startswith("/v1/messages") or self.path.startswith("/v1/messages/count_tokens"):
            self._json({"input_tokens": 10})
            return
        FakeMessages.count += 1
        has_result = "tool_result" in json.dumps(body.get("messages", []))
        wants_tool = bool(body.get("tools")) and not has_result
        if wants_tool:
            block = {"type": "tool_use", "id": "toolu_01", "name": "Read", "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps({"file_path": self.target})}
            payload = _message(self.count, block, delta, "tool_use",
                               {"input_tokens": 1200, "output_tokens": 40, "cache_read_input_tokens": 0})
        else:
            block = {"type": "text", "text": ""}
            delta = {"type": "text_delta", "text": "The note says: ship on Friday."}
            payload = _message(self.count, block, delta, "end_turn",
                               {"input_tokens": 300, "output_tokens": 12, "cache_read_input_tokens": 1100})
        if body.get("stream"):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            self.wfile.write(payload)
        else:
            self._json({"id": f"msg_{self.count}", "type": "message", "role": "assistant", "model": MODEL,
                        "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
                        "usage": {"input_tokens": 10, "output_tokens": 2}})

    def do_GET(self) -> None:
        self._json({})

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.end_headers()

    def _json(self, data: object) -> None:
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _read_body(request: BaseHTTPRequestHandler) -> bytes:
    """Detailed beta tracing exports with chunked encoding, the regular exporter with a length."""
    if "content-length" in request.headers:
        return request.rfile.read(int(request.headers["content-length"]))
    body = b""
    while size := int(request.rfile.readline(), 16):
        body += request.rfile.read(size)
        request.rfile.readline()
    request.rfile.readline()
    return body


class OtlpSink(BaseHTTPRequestHandler):
    traces: list[dict[str, Any]] = []
    metrics: list[dict[str, Any]] = []
    logs: list[dict[str, Any]] = []

    def log_message(self, *_: object) -> None:
        return

    def do_POST(self) -> None:
        raw = _read_body(self)
        signal = {"/v1/traces": OtlpSink.traces, "/v1/metrics": OtlpSink.metrics, "/v1/logs": OtlpSink.logs}
        if self.path in signal:
            signal[self.path].append(json.loads(raw))
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")


def _serve(handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _scrub(node: Any) -> Any:
    if isinstance(node, dict):
        if node.get("key") in _SCRUB:
            return None
        return {k: _scrub(v) for k, v in node.items()}
    if isinstance(node, list):
        return [x for x in (_scrub(v) for v in node) if x is not None]
    if isinstance(node, str):
        return _WORK_DIR.sub("/work", node)
    return node


def _telemetry_env(sink_port: int, metrics: bool) -> dict[str, str]:
    common = {
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_EXPORTER_OTLP_PROTOCOL": "http/json",
        "OTEL_EXPORTER_OTLP_ENDPOINT": f"http://127.0.0.1:{sink_port}", "OTEL_SERVICE_NAME": "weather-agent",
    }
    if metrics:
        return common | {
            "OTEL_TRACES_EXPORTER": "none", "OTEL_METRICS_EXPORTER": "otlp", "OTEL_LOGS_EXPORTER": "otlp",
            "OTEL_METRIC_EXPORT_INTERVAL": "500", "OTEL_LOGS_EXPORT_INTERVAL": "500",
        }
    return common | {
        "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA": "1", "OTEL_TRACES_EXPORTER": "otlp",
        "OTEL_METRICS_EXPORTER": "none", "OTEL_LOGS_EXPORTER": "none", "OTEL_TRACES_EXPORT_INTERVAL": "500",
        "ENABLE_BETA_TRACING_DETAILED": "1", "BETA_TRACING_ENDPOINT": f"http://127.0.0.1:{sink_port}",
        "OTEL_LOG_USER_PROMPTS": "1", "OTEL_LOG_TOOL_DETAILS": "1", "OTEL_LOG_TOOL_CONTENT": "1",
    }


def _write(path: Path, body: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_scrub(body), indent=2, sort_keys=True) + "\n")


def _write_traces(out: Path) -> None:
    spans = [rs for req in OtlpSink.traces for rs in req.get("resourceSpans", [])]
    _write(out, {"resourceSpans": spans})
    count = sum(len(ss["spans"]) for rs in spans for ss in rs["scopeSpans"])
    print(f"wrote {count} spans to {out}")


def _write_metrics_and_logs(out: Path) -> None:
    metrics = [rm for req in OtlpSink.metrics for rm in req.get("resourceMetrics", [])]
    logs = [rl for req in OtlpSink.logs for rl in req.get("resourceLogs", [])]
    _write(out / "metrics.json", {"resourceMetrics": metrics})
    _write(out / "logs.json", {"resourceLogs": logs})
    names = sorted({m["name"] for rm in metrics for sm in rm["scopeMetrics"] for m in sm["metrics"]})
    records = sum(len(sl["logRecords"]) for rl in logs for sl in rl["scopeLogs"])
    print(f"wrote metrics {names} and {records} events to {out}")


def main(out: Path, fail_tool: bool = False, metrics: bool = False) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        note = work / "notes.txt"
        if not fail_tool:
            note.write_text("ship on Friday\n")
        FakeMessages.target = str(note)
        api, sink = _serve(FakeMessages), _serve(OtlpSink)
        env = {
            "PATH": os.environ["PATH"], "HOME": tmp,
            "ANTHROPIC_API_KEY": "fake", "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{api.server_port}",
            "CLAUDE_CODE_ENTRYPOINT": "sdk-py", "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        } | _telemetry_env(sink.server_port, metrics)
        subprocess.run(
            ["claude", "-p", "What does notes.txt say?", "--model", MODEL, "--allowedTools", "Read",
             "--max-turns", "3", "--system-prompt", "You answer questions about the user's notes."],
            cwd=work, env=env, check=True, timeout=120, capture_output=True, stdin=subprocess.DEVNULL,
        )
        api.shutdown()
        sink.shutdown()
    if metrics:
        _write_metrics_and_logs(out)
    else:
        _write_traces(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]), fail_tool="--fail-tool" in sys.argv[2:], metrics="--metrics" in sys.argv[2:])
