"""A recorded telemetry fixture and the golden snapshot of its normalised form."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from beacon.domain.spans import Span

SNAPSHOT_PREFIXES = ("gen_ai.", "beacon.", "error.")


@dataclass(frozen=True, slots=True)
class FixtureMeta:
    sdk: str
    package: str
    version: str
    method: str
    operations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Fixture:
    name: str
    meta: FixtureMeta
    payload: dict[str, Any]
    expected: list[dict[str, Any]] | None


def _snapshot_value(value: object) -> object:
    return round(value, 9) if isinstance(value, float) else value


def snapshot(spans: Sequence[Span], order: Sequence[str]) -> list[dict[str, Any]]:
    """The part of normalised spans a conformance test pins: names and convention attributes.

    Spans are listed in the order their ids appear in `order` (the fixture's input order).
    """
    position = {span_id: i for i, span_id in enumerate(order)}
    ordered = sorted(spans, key=lambda s: position.get(s.span_id, len(position)))
    return [
        {
            "name": s.name,
            "attributes": {
                k: _snapshot_value(v)
                for k, v in sorted(s.attributes.items())
                if k.startswith(SNAPSHOT_PREFIXES)
            },
        }
        for s in ordered
    ]


def apply_snapshot(spans: Sequence[Span], expected: Sequence[dict[str, Any]]) -> list[Span]:
    """Rebuild normalised spans from a fixture's input spans and its golden snapshot.

    The snapshot lists one entry per input span, in input order, so entry i renames span i and
    replaces its attributes. Timing, ids, status and resource come from the input.
    """
    if len(spans) != len(expected):
        raise ValueError(f"{len(spans)} input spans but {len(expected)} snapshot entries")
    return [
        span.with_changes(name=entry["name"], attributes=dict(entry["attributes"]))
        for span, entry in zip(spans, expected, strict=True)
    ]
