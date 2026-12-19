"""Findings as log lines: one per finding, next to the run they are about."""

import json
from collections.abc import Sequence

from beacon.domain.content_log import LogLine, conversation_of
from beacon.domain.findings import Finding
from beacon.domain.messages import agent_names
from beacon.domain.spans import Span


def finding_lines(spans: Sequence[Span], findings: Sequence[Finding]) -> list[LogLine]:
    by_id = {s.span_id: s for s in spans}
    names = agent_names(spans)
    lines: list[LogLine] = []
    for f in findings:
        span = by_id[f.span_id]
        body = {
            "v": 1,
            "rule": f.rule,
            "title": f.title,
            "detail": f.detail,
            "span_id": f.span_id,
            "severity": f.severity,
        }
        fields = {
            "trace_id": span.trace_id,
            "span_id": f.span_id,
            "conversation_id": conversation_of(span)[:256],
            "agent": names.get(f.span_id, str(span.resource.get("service.name", "")))[:256],
            "rule": f.rule,
        }
        lines.append(LogLine(span.end_ns, json.dumps(body), fields, key=(f.rule, f.span_id)))
    return lines
