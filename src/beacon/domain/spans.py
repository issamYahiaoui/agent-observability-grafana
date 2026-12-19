"""The span model Beacon reasons about: a flat, SDK-neutral view of one OTLP span."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum

type AttributeValue = str | bool | int | float | list[str] | list[bool] | list[int] | list[float]
type Attributes = Mapping[str, AttributeValue]


class StatusCode(StrEnum):
    UNSET = "unset"
    OK = "ok"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class Span:
    trace_id: str
    span_id: str
    parent_span_id: str
    name: str
    scope: str
    start_ns: int
    end_ns: int
    attributes: Attributes = field(default_factory=dict[str, AttributeValue])
    resource: Attributes = field(default_factory=dict[str, AttributeValue])
    status: StatusCode = StatusCode.UNSET
    kind: int = 1

    @property
    def operation(self) -> str | None:
        value = self.attributes.get("gen_ai.operation.name")
        return value if isinstance(value, str) else None

    @property
    def duration_s(self) -> float:
        return (self.end_ns - self.start_ns) / 1e9

    @property
    def failed(self) -> bool:
        return self.status is StatusCode.ERROR or "error.type" in self.attributes

    def number(self, key: str) -> float:
        """A numeric attribute, or 0 when it is missing or not a number."""
        value = self.attributes.get(key)
        return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0.0

    def with_changes(self, **changes: object) -> "Span":
        return replace(self, **changes)  # type: ignore[arg-type]
