"""Record one LangGraph tool-calling graph run, instrumented by OpenInference."""

import sys
from pathlib import Path

import httpx
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from openinference.instrumentation.langchain import LangChainInstrumentor

from recorders.fake_openai import MODEL, scripted_transport
from recorders.otlp import recording


@tool
def get_weather(city: str) -> str:
    """Return the weather for a city."""
    return f"Sunny in {city}"


def build_graph() -> object:
    transport = scripted_transport("get_weather", {"city": "Lisbon"}, "It is sunny in Lisbon.")
    llm = ChatOpenAI(model=MODEL, api_key="fake", http_client=httpx.Client(transport=transport))
    model = llm.bind_tools([get_weather])

    def agent(state: MessagesState) -> dict[str, list[object]]:
        return {"messages": [model.invoke(state["messages"])]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", agent)
    graph.add_node("tools", ToolNode([get_weather]))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")
    return graph.compile(name="weather_agent")


def main(out: Path) -> None:
    with recording("weather-agent", out) as provider:
        instrumentor = LangChainInstrumentor()
        instrumentor.instrument(tracer_provider=provider)
        graph = build_graph()
        graph.invoke({"messages": [HumanMessage("What is the weather in Lisbon?")]})  # type: ignore[attr-defined]
        instrumentor.uninstrument()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
