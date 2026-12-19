"""Uploads one conversation with Grafana's agento11y SDK in its HTTP mode, to `beacon serve`.

No model is called: the SDK records what the app tells it, and this app tells it an invented turn.
Prints the conversation id.
"""

import os
import sys
import uuid

from agento11y import (
    AuthConfig,
    Client,
    ClientConfig,
    GenerationExportConfig,
    GenerationStart,
    ModelRef,
    TokenUsage,
    ToolCall,
    ToolDefinition,
    ToolResult,
    assistant_text_message,
    user_text_message,
)
from agento11y.models import ContentCaptureMode, Message, MessageRole, tool_call_part, tool_result_part


def main() -> None:
    conversation = f"weather-{uuid.uuid4().hex}"
    token = os.environ["BEACON_AGENTO11Y_TOKEN"]
    client = Client(
        ClientConfig(
            generation_export=GenerationExportConfig(
                protocol="http",
                endpoint=os.environ.get("BEACON_SERVE_URL", "http://localhost:4320"),
                auth=AuthConfig(mode="bearer", bearer_token=token),
                max_retries=0,
            ),
            content_capture=ContentCaptureMode.FULL,
        )
    )
    question = user_text_message("What is the weather in Lisbon?")
    call = ToolCall(id="call_1", name="get_weather", input_json=b'{"city":"Lisbon"}')
    result = ToolResult(tool_call_id="call_1", name="get_weather", content="Sunny in Lisbon")
    asks = Message(role=MessageRole.ASSISTANT, parts=[tool_call_part(call)])
    says = Message(role=MessageRole.TOOL, parts=[tool_result_part(result)])

    def start(*parents: str) -> GenerationStart:
        return GenerationStart(
            conversation_id=conversation,
            agent_name="weather_agent",
            agent_version="1.4.0",
            model=ModelRef(provider="openai", name="gpt-4o-mini"),
            system_prompt="Answer weather questions.",
            tools=[ToolDefinition(name="get_weather", description="Weather in a city", type="function")],
            parent_generation_ids=list(parents),
        )

    with client.start_generation(start()) as first:
        usage = TokenUsage(input_tokens=120, output_tokens=18)
        first.set_result(input=[question], output=[asks], stop_reason="tool_calls", usage=usage)
    sent = first.last_generation
    with client.start_generation(start(sent.id if sent else "")) as second:
        second.set_result(
            input=[question, asks, says],
            output=[assistant_text_message("It is sunny in Lisbon.")],
            stop_reason="stop",
            usage=TokenUsage(input_tokens=160, output_tokens=24, cache_read_input_tokens=96),
        )
    client.flush()  # raises when the upload was refused
    client.shutdown()
    print(conversation)


if __name__ == "__main__":
    sys.exit(main())
