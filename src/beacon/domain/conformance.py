"""Pure checks that a set of normalised spans follows the pinned GenAI conventions."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from beacon.domain import conventions as c
from beacon.domain.spans import Span


@dataclass(frozen=True, slots=True)
class Violation:
    span_name: str
    rule: str
    detail: str


@dataclass(frozen=True, slots=True)
class ConformanceReport:
    source: str
    operations: frozenset[str]
    violations: tuple[Violation, ...]
    missing_operations: frozenset[str]

    @property
    def passed(self) -> bool:
        return not self.violations and not self.missing_operations


def _subject(span: Span, operation: str) -> str | None:
    key = c.NAME_SUBJECT.get(operation)
    value = span.attributes.get(key) if key else None
    return value if isinstance(value, str) else None


def _check_name(span: Span, operation: str) -> Iterable[Violation]:
    if operation not in c.NAME_SUBJECT:
        return
    expected = c.expected_span_name(operation, _subject(span, operation))
    if span.name != expected:
        yield Violation(span.name, "span-name", f"expected {expected!r}")


def _check_required(span: Span, operation: str) -> Iterable[Violation]:
    for key in c.REQUIRED.get(operation, ()):
        if span.attributes.get(key) in (None, ""):
            yield Violation(span.name, "required-attribute", f"{key} is missing")


def _check_tokens(span: Span, operation: str) -> Iterable[Violation]:
    for key in c.TOKEN_ATTRIBUTES:
        value = span.attributes.get(key)
        if value is None:
            continue
        if operation not in c.INFERENCE_OPERATIONS:
            yield Violation(span.name, "usage-placement", f"{key} on a {operation} span double counts")
        elif isinstance(value, bool) or not isinstance(value, int) or value < 0:
            yield Violation(span.name, "token-type", f"{key}={value!r} is not a non-negative integer")


def _check_forbidden(span: Span, capture_content: bool) -> Iterable[Violation]:
    for key in span.attributes:
        if key in c.FORBIDDEN_KEYS or key.startswith(c.FORBIDDEN_PREFIXES):
            yield Violation(span.name, "foreign-attribute", f"{key} should have been mapped or removed")
        elif not capture_content and key in c.CONTENT_KEYS:
            yield Violation(span.name, "content-recorded", f"{key} must not be recorded by default")


def check_span(span: Span, *, capture_content: bool = False) -> list[Violation]:
    found = list(_check_forbidden(span, capture_content))
    operation = span.operation
    if operation is None:
        return found
    if operation not in c.OPERATIONS:
        return [*found, Violation(span.name, "unknown-operation", f"{operation!r} is not a GenAI operation")]
    found += _check_name(span, operation)
    found += _check_required(span, operation)
    found += _check_tokens(span, operation)
    return found


def check_spans(
    source: str, spans: Sequence[Span], expected_operations: Iterable[str], *, capture_content: bool = False
) -> ConformanceReport:
    violations = tuple(v for span in spans for v in check_span(span, capture_content=capture_content))
    seen = frozenset(op for op in (s.operation for s in spans) if op is not None)
    return ConformanceReport(source, seen, violations, frozenset(expected_operations) - seen)
