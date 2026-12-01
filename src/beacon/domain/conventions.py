"""What the pinned OpenTelemetry GenAI semantic conventions require of a normalised span.

Pinned to open-telemetry/semantic-conventions-genai v0.1.0 (see docs/adr/0002).
"""

from typing import Final

SEMCONV_REPOSITORY: Final = "open-telemetry/semantic-conventions-genai"
SEMCONV_VERSION: Final = "v0.1.0"

OPERATIONS: Final = frozenset(
    {
        "chat",
        "generate_content",
        "realtime_inference",
        "user_speech",
        "text_completion",
        "embeddings",
        "retrieval",
        "fetch_response",
        "create_agent",
        "invoke_agent",
        "execute_tool",
        "invoke_workflow",
        "invoke_runner",
        "plan",
        "search_memory",
        "create_memory",
        "update_memory",
        "upsert_memory",
        "delete_memory",
        "create_memory_store",
        "delete_memory_store",
    }
)

INFERENCE_OPERATIONS: Final = frozenset({"chat", "generate_content", "text_completion", "realtime_inference"})

#: Attribute that names the subject of each operation's span name: "{operation} {subject}".
NAME_SUBJECT: Final = {
    "chat": "gen_ai.request.model",
    "generate_content": "gen_ai.request.model",
    "text_completion": "gen_ai.request.model",
    "embeddings": "gen_ai.request.model",
    "execute_tool": "gen_ai.tool.name",
    "invoke_agent": "gen_ai.agent.name",
}

REQUIRED: Final = {
    "chat": ("gen_ai.provider.name", "gen_ai.request.model"),
    "embeddings": ("gen_ai.provider.name", "gen_ai.request.model"),
    "execute_tool": ("gen_ai.tool.name",),
    "invoke_agent": ("gen_ai.agent.name",),
}

TOKEN_ATTRIBUTES: Final = (
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens",
    "gen_ai.usage.cache_read.input_tokens",
)

#: Names that must not survive normalisation: deprecated GenAI names and other vendors' namespaces.
FORBIDDEN_KEYS: Final = frozenset({"gen_ai.system"})
FORBIDDEN_PREFIXES: Final = ("llm.", "ai.", "gen_ai.aggregated_usage.", "logfire.", "lk.pii.")

#: Content attributes dropped unless content capture is switched on.
CONTENT_KEYS: Final = frozenset(
    {
        "gen_ai.input.messages",
        "gen_ai.output.messages",
        "gen_ai.system_instructions",
        "gen_ai.tool.call.arguments",
        "gen_ai.tool.call.result",
        "gen_ai.tool.definitions",
        "input.value",
        "output.value",
        "pydantic_ai.all_messages",
        "user_prompt",
    }
)


def expected_span_name(operation: str, subject: str | None) -> str:
    return f"{operation} {subject}" if subject else operation
