"""Record one turn with Grafana's agento11y SDK in its OpenTelemetry export mode.

No model is called: the SDK records what the app tells it, so the app here tells it an invented turn.
The app's own request span keeps the two generations and the tool call in one trace.
"""

import os
import sys
from pathlib import Path

from agento11y import (
    Client,
    ClientConfig,
    GenerationExportConfig,
    GenerationStart,
    ModelRef,
    TokenUsage,
    ToolCall,
    ToolDefinition,
    ToolExecutionStart,
    ToolResult,
    assistant_text_message,
    user_text_message,
)
from agento11y.models import ContentCaptureMode, Message, MessageRole, tool_call_part, tool_result_part

from recorders.otlp import recording

ARGUMENTS = b'{"city":"Lisbon"}'


def main(out: Path) -> None:
    os.environ["AGENTO11Y_ENABLE_EXPERIMENTAL_FEATURES"] = "true"  # the SDK's own switch for this mode
    question = user_text_message("What is the weather in Lisbon?")
    asks = Message(
        role=MessageRole.ASSISTANT,
        parts=[tool_call_part(ToolCall(id="call_1", name="get_weather", input_json=ARGUMENTS))],
    )
    says = Message(
        role=MessageRole.TOOL,
        parts=[
            tool_result_part(ToolResult(tool_call_id="call_1", name="get_weather", content="Sunny in Lisbon"))
        ],
    )
    identity = {"conversation_id": "weather-1", "agent_name": "weather_agent", "agent_version": "1.4.0"}
    start = GenerationStart(
        model=ModelRef(provider="openai", name="gpt-4o-mini"),
        system_prompt="Answer weather questions.",
        tools=[ToolDefinition(name="get_weather", description="Weather in a city", type="function")],
        **identity,
    )
    with recording("weather-agent", out) as provider:
        client = Client(
            ClientConfig(
                generation_export=GenerationExportConfig(protocol="otel"),
                tracer_provider=provider,
                content_capture=ContentCaptureMode.FULL,
            )
        )
        with provider.get_tracer("weather-app").start_as_current_span("POST /ask"):
            with client.start_generation(start) as first:
                first.set_result(
                    input=[question],
                    output=[asks],
                    stop_reason="tool_calls",
                    usage=TokenUsage(input_tokens=120, output_tokens=18),
                )
            tool = ToolExecutionStart(
                tool_name="get_weather", tool_call_id="call_1", tool_type="function", **identity
            )
            with client.start_tool_execution(tool) as ran:
                ran.set_result(arguments={"city": "Lisbon"}, result="Sunny in Lisbon")
            with client.start_generation(start) as second:
                second.set_result(
                    input=[question, asks, says],
                    output=[assistant_text_message("It is sunny in Lisbon.")],
                    stop_reason="stop",
                    usage=TokenUsage(input_tokens=160, output_tokens=24, cache_read_input_tokens=96),
                )
        for recorder in (first, second, ran):
            if recorder.err() is not None:
                raise recorder.err()
        client.shutdown()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
