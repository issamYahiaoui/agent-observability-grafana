"""Stands in for a provider, so the example can be tried without a key: python fake_provider.py [port]

Like a real model, it asks for the tool again when the tool failed. It gives up after three failures.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


def reply(messages: list[dict[str, Any]]) -> dict[str, Any]:
    results = [m["content"] for m in messages if m["role"] == "tool"]
    if results and not results[-1].startswith("error"):
        return {"role": "assistant", "content": f"Order A-1042 was {results[-1]}."}
    if len(results) == 3:
        return {"role": "assistant", "content": "I could not look up that order."}
    function = {"name": "lookup_order", "arguments": '{"order_id": "A-1042"}'}
    call = {"id": f"call_{len(results) + 1}", "type": "function", "function": function}
    return {"role": "assistant", "content": None, "tool_calls": [call]}


class Provider(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        usage = {"prompt_tokens": 40 + 10 * len(request["messages"]), "completion_tokens": 12}
        body = json.dumps({"choices": [{"message": reply(request["messages"])}], "usage": usage}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8788), Provider).serve_forever()
