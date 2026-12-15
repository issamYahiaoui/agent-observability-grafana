"""Drift between the pinned GenAI conventions and a newer state of the same registry.

Beacon's rules and dashboards rely on a set of `gen_ai.*` names. When the conventions move on,
some of those names get renamed, deprecated or dropped. This module compares two registries,
the pinned release and a newer one, and reports what changed for the names Beacon uses.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class Kind(StrEnum):
    ATTRIBUTE = "attribute"
    METRIC = "metric"
    EVENT = "event"
    OPERATION = "operation"


class Change(StrEnum):
    REMOVED = "removed"
    RENAMED = "renamed"
    DEPRECATED = "deprecated"


@dataclass(frozen=True, slots=True)
class Deprecation:
    reason: str
    renamed_to: str | None = None
    note: str = ""


@dataclass(frozen=True, slots=True)
class Registry:
    """The names one state of the conventions defines, each with its deprecation if it has one."""

    attributes: Mapping[str, Deprecation | None] = field(default_factory=dict[str, Deprecation | None])
    metrics: Mapping[str, Deprecation | None] = field(default_factory=dict[str, Deprecation | None])
    events: Mapping[str, Deprecation | None] = field(default_factory=dict[str, Deprecation | None])
    #: Members of the `gen_ai.operation.name` enum.
    operations: Mapping[str, Deprecation | None] = field(default_factory=dict[str, Deprecation | None])

    def by_kind(self, kind: Kind) -> Mapping[str, Deprecation | None]:
        return {
            Kind.ATTRIBUTE: self.attributes,
            Kind.METRIC: self.metrics,
            Kind.EVENT: self.events,
            Kind.OPERATION: self.operations,
        }[kind]


@dataclass(frozen=True, slots=True, order=True)
class Drift:
    kind: Kind
    name: str
    change: Change
    detail: str


@dataclass(frozen=True, slots=True)
class DriftReport:
    pinned: str
    latest: str
    #: Used names the pinned release defines, by kind; these are the ones checked.
    checked: Mapping[Kind, frozenset[str]]
    drifts: tuple[Drift, ...]
    #: `gen_ai.*` attributes and metrics that are new since the pinned release (informational).
    added: tuple[str, ...]

    @property
    def has_drift(self) -> bool:
        return bool(self.drifts)

    @property
    def checked_count(self) -> int:
        return sum(len(names) for names in self.checked.values())


_DOTTED = re.compile(r"(?<![A-Za-z0-9_.])gen_ai(?:\.[a-z0-9_]+)+")


def _prometheus(name: str) -> re.Pattern[str]:
    """How an OTLP name appears in PromQL: dots become underscores, metrics gain a unit suffix."""
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name.replace(".", "_")) + r"(?![A-Za-z0-9])")


def used_names(texts: Iterable[str], pinned: Registry) -> dict[Kind, frozenset[str]]:
    """The names of the pinned registry that appear in `texts`, dotted or in their PromQL form."""
    corpus = "\n".join(texts)
    dotted = set(_DOTTED.findall(corpus))
    used: dict[Kind, frozenset[str]] = {}
    for kind in (Kind.ATTRIBUTE, Kind.METRIC, Kind.EVENT):
        names = pinned.by_kind(kind)
        found = {n for n in names if n in dotted}
        if kind is not Kind.EVENT:
            found |= {n for n in names if n not in found and _prometheus(n).search(corpus)}
        used[kind] = frozenset(found)
    return used


def _change(kind: Kind, name: str, latest: Registry) -> Drift | None:
    current = latest.by_kind(kind)
    if name not in current:
        return Drift(kind, name, Change.REMOVED, "no longer defined")
    deprecation = current[name]
    if deprecation is None:
        return None
    if deprecation.renamed_to:
        return Drift(kind, name, Change.RENAMED, f"renamed to {deprecation.renamed_to}")
    detail = deprecation.reason + (f": {deprecation.note}" if deprecation.note else "")
    return Drift(kind, name, Change.DEPRECATED, detail)


def compare(
    used: Mapping[Kind, frozenset[str]],
    operations: Iterable[str],
    pinned: Registry,
    latest: Registry,
    *,
    pinned_ref: str,
    latest_ref: str,
) -> DriftReport:
    """Report every used name that the latest registry renamed, deprecated or removed."""
    checked = dict(used)
    checked[Kind.OPERATION] = frozenset(op for op in operations if op in pinned.operations)
    drifts = sorted(
        drift
        for kind, names in checked.items()
        for name in names
        if pinned.by_kind(kind).get(name) is None  # already deprecated when pinned: not new drift
        and (drift := _change(kind, name, latest)) is not None
    )
    added = sorted(
        name
        for kind in (Kind.ATTRIBUTE, Kind.METRIC)
        for name, deprecation in latest.by_kind(kind).items()
        if name.startswith("gen_ai.") and deprecation is None and name not in pinned.by_kind(kind)
    )
    return DriftReport(pinned_ref, latest_ref, checked, tuple(drifts), tuple(added))


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def render_text(report: DriftReport) -> str:
    lines = [
        f"GenAI conventions drift: pinned {report.pinned} against {report.latest}",
        f"checked {report.checked_count} names Beacon uses: "
        + ", ".join(_count(len(report.checked.get(k, ())), k) for k in Kind),
    ]
    if report.drifts:
        lines.append(f"{len(report.drifts)} changed:")
        lines += [f"  {d.change:10} {d.kind:9} {d.name}: {d.detail}" for d in report.drifts]
    else:
        lines.append("no renamed, deprecated or removed names")
    if report.added:
        lines.append(
            f"{len(report.added)} new gen_ai names since {report.pinned}: " + ", ".join(report.added)
        )
    return "\n".join(lines) + "\n"


def render_markdown(report: DriftReport) -> str:
    lines = [
        f"## GenAI conventions drift: {report.pinned} against {report.latest}",
        "",
        f"Checked {report.checked_count} names that Beacon's collector rules and dashboards use.",
        "",
    ]
    if report.drifts:
        lines += ["| Change | Kind | Name | Detail |", "|---|---|---|---|"]
        lines += [
            f"| {d.change} | {d.kind} | `{d.name}` | {d.detail.replace('|', r'\|')} |" for d in report.drifts
        ]
    else:
        lines.append("No renamed, deprecated or removed names.")
    if report.added:
        lines += [
            "",
            f"New `gen_ai` names since {report.pinned}: " + ", ".join(f"`{n}`" for n in report.added),
        ]
    return "\n".join(lines) + "\n"
