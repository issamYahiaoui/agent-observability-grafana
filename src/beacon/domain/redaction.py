"""Mask secrets in text and JSON values before they are written to a file.

Tool arguments are JSON, so a secret is found by its own shape ("sk-...") or by the key it sits
under ("password"). Patterns catch common secrets, not every one: review a file before sharing it.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, cast

MASK: Final = "[redacted]"

_SECRET_NAME: Final = (
    r"(?:password|passwd|secret|api[_-]?key|access[_-]?key|private[_-]?key|credentials?"
    r"|(?:access|auth|refresh|bearer|session|id)[_-]?token|authorization)"
)
_SECRET_KEY: Final = re.compile(rf"(?i)(?:{_SECRET_NAME}|^token)$")

# Every repeated part starts at a fixed word or a boundary, so long text costs linear time.
_COMMON_SECRETS: Final = tuple(
    re.compile(pattern)
    for pattern in (
        # PEM private keys; one whose end was cut off is masked to the end of the text
        r"(?s)-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,40}PRIVATE KEY-----|\Z)",
        r"\b[sr]k[-_][A-Za-z0-9_-]{16,}",  # OpenAI, Anthropic, Stripe
        r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",  # AWS access key id
        r"\bAIza[A-Za-z0-9_-]{30,}",  # Google
        r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{16,})",
        r"\b(?:xox[a-z]-[A-Za-z0-9-]{10,}|hf_[A-Za-z0-9]{20,}|npm_[A-Za-z0-9]{20,})",
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*",  # JSON web token
        r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}",
        r"(?<=://)[^\s/:@]{0,256}:[^\s/@]{1,256}(?=@)",  # user:password in a URL
        rf"(?i){_SECRET_NAME}[\"']?\s{{0,8}}[:=]\s{{0,8}}(?:\"[^\"]*\"|'[^']*'|[^\s\"',;]+)",
        r"(?<![\w.%+-])[\w.%+-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}\b",  # email
    )
)


class InvalidRedactionPatternError(ValueError):
    """A redaction pattern given by the user is not a valid regular expression."""


@dataclass(frozen=True, slots=True)
class Redactor:
    """Masks common secrets, and every match of the user's own patterns.

    Patterns are tried on one string or number of a JSON value at a time, not on its JSON text.
    """

    extra: tuple[re.Pattern[str], ...] = ()

    @classmethod
    def with_patterns(cls, sources: Iterable[str]) -> "Redactor":
        patterns: list[re.Pattern[str]] = []
        for source in sources:
            try:
                patterns.append(re.compile(source))
            except re.error as error:
                raise InvalidRedactionPatternError(
                    f"invalid redaction pattern {source!r}: {error}"
                ) from error
        return cls(tuple(patterns))

    def text(self, value: str) -> str:
        # The user's patterns go first: a built-in one could mask half of what they describe.
        for pattern in (*self.extra, *_COMMON_SECRETS):
            value = pattern.sub(MASK, value)
        return value

    def value(self, value: Any) -> Any:
        """A JSON value with every string in it masked, and all that sits under a secret's name."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, Mapping):
            return {
                self.text(key): MASK if _SECRET_KEY.search(key) else self.value(item)
                for key, item in cast(Mapping[str, Any], value).items()
            }
        if isinstance(value, list):
            return [self.value(item) for item in cast(list[Any], value)]
        if isinstance(value, int | float) and self.text(str(value)) != str(value):
            return MASK  # an account number is as secret as a number as it is as text
        return value
