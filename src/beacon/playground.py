"""The browser playground's entry point: OTLP/JSON text in, a plain JSON-ready report out.

It runs in Pyodide on the project site and at build time to prerender the first example. It
validates the input, calls the same domain code the conformance tests use, and maps every
failure to a readable message instead of a traceback.
"""

import hashlib
import json
from typing import Any

from pydantic import ValidationError

from beacon import __version__
from beacon.adapters.otlp_json import parse_traces
from beacon.domain import conventions as c
from beacon.domain.conformance import check_spans
from beacon.domain.findings import find_problems
from beacon.domain.panels import overview
from beacon.domain.runs import ARGUMENTS_HASH, is_tool_call
from beacon.domain.spans import Span
from beacon.domain.trajectory import trajectory_from_spans

MAX_INPUT_BYTES = 1_000_000
MAX_SPANS = 2_000
_MAX_ERRORS_SHOWN = 5


class InputError(ValueError):
    """The pasted text is not a trace Beacon can read."""


def _load(text: str) -> object:
    if len(text.encode()) > MAX_INPUT_BYTES:
        raise InputError(f"The input is over {MAX_INPUT_BYTES // 1000} kB; paste a single trace.")
    if not text.strip():
        raise InputError("The input is empty; paste an OTLP/JSON trace export.")
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise InputError(
            f"Not valid JSON: {error.msg} at line {error.lineno}, column {error.colno}."
        ) from None


def _location(loc: tuple[int | str, ...]) -> str:
    return "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in loc).lstrip(".")


def _spans(payload: object) -> list[Span]:
    if not isinstance(payload, dict) or "resourceSpans" not in payload:
        raise InputError('Expected an OTLP/JSON trace export: an object with a "resourceSpans" list.')
    try:
        spans = parse_traces(payload)  # pyright: ignore[reportUnknownArgumentType]
    except ValidationError as error:
        problems = [f"{_location(e['loc'])}: {e['msg']}" for e in error.errors()[:_MAX_ERRORS_SHOWN]]
        raise InputError("Not a valid OTLP/JSON trace export:\n" + "\n".join(problems)) from None
    if not spans:
        raise InputError("The export has no spans.")
    if len(spans) > MAX_SPANS:
        raise InputError(f"The export has {len(spans)} spans; the playground reads up to {MAX_SPANS}.")
    return spans


def _span_row(span: Span, first_ns: int) -> dict[str, Any]:
    tokens = (
        span.attributes.get("gen_ai.usage.input_tokens"),
        span.attributes.get("gen_ai.usage.output_tokens"),
    )
    return {
        "name": span.name,
        "operation": span.operation or "",
        "start_ms": round((span.start_ns - first_ns) / 1e6, 1),
        "duration_ms": round(span.duration_s * 1000, 1),
        "tokens": "" if tokens == (None, None) else f"{tokens[0] or 0}/{tokens[1] or 0}",
        "status": span.status.value,
        "attributes": dict(span.attributes),
    }


def _problems(spans: list[Span]) -> list[dict[str, str]] | None:
    """What `beacon serve` would report about this run. None without an agent run to judge."""
    if not any(s.operation == "invoke_agent" for s in spans):
        return None
    by_id = {s.span_id: s for s in spans}
    found = find_problems([_with_arguments_hash(s) for s in spans])
    return [{"title": f.title, "detail": f.detail, "span": by_id[f.span_id].name} for f in found]


def _with_arguments_hash(span: Span) -> Span:
    """The collector hashes tool arguments for the repeated-call rule; pasted spans hold them as text."""
    arguments = span.attributes.get("gen_ai.tool.call.arguments")
    if not is_tool_call(span) or arguments is None or ARGUMENTS_HASH in span.attributes:
        return span
    digest = hashlib.sha256(str(arguments).encode()).hexdigest()
    return span.with_changes(attributes={**span.attributes, ARGUMENTS_HASH: digest})


def report(spans: list[Span]) -> dict[str, Any]:
    first_ns = min(s.start_ns for s in spans)
    ordered = sorted(spans, key=lambda s: (s.start_ns, s.span_id))
    conformance = check_spans("input", ordered, ())
    figures = overview(ordered)
    trajectory = trajectory_from_spans(ordered)
    return {
        "ok": True,
        "beacon": __version__,
        "conventions": f"{c.SEMCONV_REPOSITORY} {c.SEMCONV_VERSION}",
        "passed": conformance.passed,
        "violations": [
            {"span": v.span_name, "rule": v.rule, "detail": v.detail} for v in conformance.violations
        ],
        "problems": _problems(ordered),
        "spans": [_span_row(s, first_ns) for s in ordered],
        "overview": {
            "agent_runs": figures.agent_runs,
            "run_duration_s": figures.run_duration_s,
            "tokens": figures.tokens,
            "input_tokens": figures.input_tokens,
            "output_tokens": figures.output_tokens,
            "cost_usd": figures.cost_usd,
            "tool_calls": figures.tool_calls,
            "tool_error_rate": figures.tool_error_rate,
            "cache_hit_share": figures.cache_hit_share,
            "time_to_first_chunk_s": figures.time_to_first_chunk_s,
        },
        "trajectory": trajectory.to_c1() if trajectory else None,
    }


def inspect(text: str) -> str:
    """Check pasted OTLP/JSON against the pinned conventions. Returns the report as JSON text."""
    try:
        result = report(_spans(_load(text)))
    except InputError as error:
        result = {"ok": False, "error": str(error)}
    return json.dumps(result)
