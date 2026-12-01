"""Record one OpenAI Agents SDK run with a tool call, instrumented by OpenInference."""

import asyncio
import sys
from pathlib import Path

import httpx
from agents import Agent, OpenAIChatCompletionsModel, Runner, function_tool, set_tracing_disabled
from openai import AsyncOpenAI
from openinference.instrumentation.openai_agents import OpenAIAgentsInstrumentor

from recorders.fake_openai import MODEL, scripted_transport
from recorders.otlp import recording


@function_tool
def get_weather(city: str) -> str:
    """Return the weather for a city."""
    return f"Sunny in {city}"


async def run() -> None:
    transport = scripted_transport("get_weather", {"city": "Lisbon"}, "It is sunny in Lisbon.")
    client = AsyncOpenAI(api_key="fake", http_client=httpx.AsyncClient(transport=transport))
    agent = Agent(
        name="weather_agent",
        instructions="Answer weather questions.",
        model=OpenAIChatCompletionsModel(model=MODEL, openai_client=client),
        tools=[get_weather],
    )
    await Runner.run(agent, "What is the weather in Lisbon?")


def main(out: Path) -> None:
    with recording("weather-agent", out) as provider:
        instrumentor = OpenAIAgentsInstrumentor()
        instrumentor.instrument(tracer_provider=provider)
        set_tracing_disabled(False)
        asyncio.run(run())
        instrumentor.uninstrument()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
