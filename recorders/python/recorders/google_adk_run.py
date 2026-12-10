"""Record one Google ADK agent run with a tool call, using a scripted model in place of Gemini.

ADK traces through the global tracer provider, so the recording provider is installed globally
before the agent runs. Content capture is switched off, as in every other recording.
"""

import asyncio
import os
import sys
from collections.abc import AsyncGenerator
from pathlib import Path

os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] = "false"
os.environ["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] = "false"

from google.adk.agents import LlmAgent  # noqa: E402
from google.adk.models.base_llm import BaseLlm  # noqa: E402
from google.adk.models.llm_request import LlmRequest  # noqa: E402
from google.adk.models.llm_response import LlmResponse  # noqa: E402
from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402
from opentelemetry import trace  # noqa: E402

from recorders.otlp import recording  # noqa: E402


class ScriptedGemini(BaseLlm):
    """Asks for the weather tool on the first turn, answers from its result on the second."""

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        answered = any(
            part.function_response for content in llm_request.contents for part in content.parts or []
        )
        if answered:
            part = types.Part(text="It is sunny in Lisbon.")
            usage = types.GenerateContentResponseUsageMetadata(
                prompt_token_count=61, candidates_token_count=7, total_token_count=68
            )
        else:
            call = types.FunctionCall(id="call_1", name="get_weather", args={"city": "Lisbon"})
            part = types.Part(function_call=call)
            usage = types.GenerateContentResponseUsageMetadata(
                prompt_token_count=42, candidates_token_count=9, total_token_count=51
            )
        yield LlmResponse(
            content=types.Content(role="model", parts=[part]),
            usage_metadata=usage,
            model_version=self.model,
            finish_reason=types.FinishReason.STOP,
        )


def get_weather(city: str) -> str:
    """Return the current weather for a city."""
    return f"Sunny in {city}"


async def run() -> None:
    agent = LlmAgent(
        name="weather_agent",
        model=ScriptedGemini(model="gemini-2.5-flash"),
        instruction="Answer weather questions.",
        tools=[get_weather],
    )
    runner = InMemoryRunner(agent=agent, app_name="weather")
    session = await runner.session_service.create_session(app_name="weather", user_id="u1")
    message = types.Content(role="user", parts=[types.Part(text="What is the weather in Lisbon?")])
    async for _ in runner.run_async(user_id="u1", session_id=session.id, new_message=message):
        pass


def main(out: Path) -> None:
    with recording("weather-agent", out) as provider:
        trace.set_tracer_provider(provider)
        asyncio.run(run())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
