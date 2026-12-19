"""A small agent whose model calls go through Tape, so that its runs can be replayed without a provider.

    python agent.py                 # sends the run to Beacon and prints its trace id
    python agent.py --out run.json  # writes the run for an exported test instead; needs no Beacon

Needs httpx, opentelemetry-sdk, opentelemetry-exporter-otlp-proto-http and trajassert.
"""

import argparse
import json
import os
from pathlib import Path
from typing import Any

import httpx
from google.protobuf.json_format import MessageToJson
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Tracer
from trajassert import load_otel

TAPE = os.environ.get("TAPE_URL", "http://127.0.0.1:8787")
OTLP = os.environ.get("BEACON_OTLP_URL", "http://127.0.0.1:4318")
MODEL = "gpt-4o-mini"
SCOPE = "where-is-my-order"
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_order",
            "description": "Status of an order",
            "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}},
        },
    }
]
ORDERS = {1042: "delivered"}


def lookup_order(order_id: str) -> str:
    return ORDERS[int(order_id)]  # the bug: order ids look like A-1042


def ask_model(tracer: Tracer, messages: list[dict[str, Any]]) -> dict[str, Any]:
    with tracer.start_as_current_span(f"chat {MODEL}") as span:
        response = httpx.post(
            f"{TAPE}/v1/chat/completions",
            json={"model": MODEL, "messages": messages, "tools": TOOLS},
            headers={
                "X-Tape-Scope": SCOPE,  # which tapes this run is recorded to and replayed from
                "Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', 'none')}",
            },
            timeout=60,
        )
        body = response.raise_for_status().json()
        reply: dict[str, Any] = body["choices"][0]["message"]
        span.set_attributes(
            {
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": "openai",
                "gen_ai.request.model": MODEL,
                "gen_ai.usage.input_tokens": body["usage"]["prompt_tokens"],
                "gen_ai.usage.output_tokens": body["usage"]["completion_tokens"],
            }
        )
        if reply.get("content"):
            answer = {"role": "assistant", "parts": [{"type": "text", "content": reply["content"]}]}
            span.set_attribute("gen_ai.output.messages", json.dumps([answer]))
        return reply


def call_tool(tracer: Tracer, call: dict[str, Any]) -> str:
    name, arguments = call["function"]["name"], call["function"]["arguments"]
    with tracer.start_as_current_span(f"execute_tool {name}") as span:
        span.set_attributes(
            {
                "gen_ai.operation.name": "execute_tool",
                "gen_ai.tool.name": name,
                "gen_ai.tool.call.id": call["id"],
                "gen_ai.tool.call.arguments": arguments,
            }
        )
        try:
            result = lookup_order(**json.loads(arguments))
        except (ValueError, KeyError) as error:
            span.set_attribute("error.type", type(error).__name__)
            return f"error: {error}"
        span.set_attribute("gen_ai.tool.call.result", result)
        return result


def run(tracer: Tracer, question: str) -> tuple[str, str]:
    """Answers the question; returns the answer and the run's trace id."""
    with tracer.start_as_current_span("invoke_agent order_agent") as span:
        span.set_attributes(
            {
                "gen_ai.operation.name": "invoke_agent",
                "gen_ai.agent.name": "order_agent",
                "beacon.tape.scope": SCOPE,  # tells Beacon which tapes hold this run
            }
        )
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        while calls := (reply := ask_model(tracer, messages)).get("tool_calls"):
            messages.append(reply)
            messages += [
                {"role": "tool", "tool_call_id": call["id"], "content": call_tool(tracer, call)}
                for call in calls
            ]
        return reply["content"], f"{span.get_span_context().trace_id:032x}"


def write_run(exporter: InMemorySpanExporter, out: Path) -> None:
    """The run as the JSON file that `beacon export-test` writes."""
    out.write_text(MessageToJson(encode_spans(exporter.get_finished_spans())), encoding="utf-8")
    out.write_text(load_otel(out).model_dump_json(indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question", nargs="?", default="Where is order A-1042?")
    parser.add_argument("--out", type=Path, help="write the run here instead of sending it to Beacon")
    args = parser.parse_args()
    memory = InMemorySpanExporter()
    provider = TracerProvider(resource=Resource.create({"service.name": "tape-example"}))
    provider.add_span_processor(
        SimpleSpanProcessor(memory if args.out else OTLPSpanExporter(f"{OTLP}/v1/traces"))
    )
    answer, trace_id = run(provider.get_tracer("order_agent"), args.question)
    provider.shutdown()
    if args.out:
        write_run(memory, args.out)
    print(answer)
    print(f"trace id: {trace_id}")


if __name__ == "__main__":
    main()
