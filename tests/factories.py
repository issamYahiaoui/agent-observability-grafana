"""Small builders for domain spans used across unit tests."""

from beacon.domain.spans import AttributeValue, Span, StatusCode


def span(
    name: str,
    attrs: dict[str, AttributeValue] | None = None,
    *,
    span_id: str = "a" * 16,
    parent: str = "",
    trace_id: str = "1" * 32,
    start: int = 0,
    end: int = 1_000_000_000,
    status: StatusCode = StatusCode.UNSET,
    scope: str = "test",
) -> Span:
    return Span(
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent,
        name=name,
        scope=scope,
        start_ns=start,
        end_ns=end,
        attributes=attrs or {},
        resource={"service.name": "svc"},
        status=status,
    )


def chat(model: str = "gpt-4o-mini", extra: dict[str, AttributeValue] | None = None) -> Span:
    return span(
        f"chat {model}",
        {
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "openai",
            "gen_ai.request.model": model,
            "gen_ai.usage.input_tokens": 10,
            "gen_ai.usage.output_tokens": 5,
            **(extra or {}),
        },
        span_id="c" * 16,
        parent="r" * 16,
    )


def tool(name: str = "search", extra: dict[str, AttributeValue] | None = None) -> Span:
    return span(
        f"execute_tool {name}",
        {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": name, **(extra or {})},
        span_id="d" * 16,
        parent="r" * 16,
    )


def agent(name: str = "helper", extra: dict[str, AttributeValue] | None = None) -> Span:
    return span(
        f"invoke_agent {name}",
        {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": name, **(extra or {})},
        span_id="r" * 16,
    )
