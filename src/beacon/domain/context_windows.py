"""Context window sizes, in tokens, read from each provider's own documentation.

Kept apart from collector/prices.json because one price prefix ("claude-sonnet-4") covers models
with different windows. A model that is not listed has no known window: nothing is guessed from a
similar name, so a missing model means a skipped rule and never a false finding.
"""

import re
from typing import Final

# Verified 2026-12-19.
_ANTHROPIC_1M: Final = 1_000_000  # https://platform.claude.com/docs/en/models/overview
_ANTHROPIC_200K: Final = 200_000  # same page
_GEMINI: Final = 1_048_576  # https://aistudio.google.com/docs/models/<model id>, "input token limit"

CONTEXT_WINDOWS: Final = {
    # https://developers.openai.com/api/docs/models/<model id>
    "gpt-4o": 128_000,
    "gpt-4o-mini": 128_000,
    "gpt-4.1": 1_047_576,
    "gpt-4.1-mini": 1_047_576,
    "gpt-6-luna": 1_050_000,
    "gpt-6.1-terra": 1_050_000,
    "gpt-6.2-sol": 1_050_000,
    "gpt-6.3-astra": 1_050_000,
    "claude-opus-4": _ANTHROPIC_200K,
    "claude-opus-4-1": _ANTHROPIC_200K,
    "claude-opus-4-5": _ANTHROPIC_200K,
    "claude-sonnet-4": _ANTHROPIC_200K,
    "claude-sonnet-4-5": _ANTHROPIC_200K,
    "claude-haiku-4-5": _ANTHROPIC_200K,
    "claude-opus-4-6": _ANTHROPIC_1M,
    "claude-opus-4-7": _ANTHROPIC_1M,
    "claude-opus-4-8": _ANTHROPIC_1M,
    "claude-opus-5": _ANTHROPIC_1M,
    "claude-opus-5-5": _ANTHROPIC_1M,
    "claude-sonnet-4-6": _ANTHROPIC_1M,
    "claude-sonnet-5": _ANTHROPIC_1M,
    "claude-sonnet-5-5": _ANTHROPIC_1M,
    "claude-haiku-5-5": _ANTHROPIC_1M,
    "claude-fable-5": _ANTHROPIC_1M,
    "claude-fable-5-1": _ANTHROPIC_1M,
    "claude-fable-5-2": _ANTHROPIC_1M,
    "gemini-2.5-flash": _GEMINI,
    "gemini-3.5-flash-lite": _GEMINI,
}

_SNAPSHOT: Final = re.compile(r"-(\d{8}|\d{4}-\d{2}-\d{2}|latest)$")


def context_window(model: str) -> int | None:
    """The window of `model` or of a dated snapshot of it; None when it is not known."""
    return CONTEXT_WINDOWS.get(_SNAPSHOT.sub("", model))
