"""Record one Pydantic AI agent run with a tool call, using the built-in TestModel."""

import sys
from pathlib import Path

from pydantic_ai import Agent
from pydantic_ai.capabilities.instrumentation import Instrumentation
from pydantic_ai.models.instrumented import InstrumentationSettings
from pydantic_ai.models.test import TestModel

from recorders.otlp import recording


def main(out: Path) -> None:
    with recording("weather-agent", out) as provider:
        agent = Agent(
            TestModel(model_name="gpt-4o-mini"),
            name="weather_agent",
            instructions="Answer weather questions.",
            capabilities=[
                Instrumentation(
                    settings=InstrumentationSettings(tracer_provider=provider, include_content=False)
                )
            ],
        )

        @agent.tool_plain
        def get_weather(city: str) -> str:
            return f"Sunny in {city}"

        agent.run_sync("What is the weather in Lisbon?")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
