"""OTLP/JSON at the boundary: validated with Pydantic, converted to and from domain spans."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from beacon.domain.evaluation import EvaluationResult
from beacon.domain.spans import Attributes, AttributeValue, Span, StatusCode

_KINDS = {
    "SPAN_KIND_UNSPECIFIED": 0,
    "SPAN_KIND_INTERNAL": 1,
    "SPAN_KIND_SERVER": 2,
    "SPAN_KIND_CLIENT": 3,
    "SPAN_KIND_PRODUCER": 4,
    "SPAN_KIND_CONSUMER": 5,
}
_STATUS = {
    0: StatusCode.UNSET,
    1: StatusCode.OK,
    2: StatusCode.ERROR,
    "STATUS_CODE_UNSET": StatusCode.UNSET,
    "STATUS_CODE_OK": StatusCode.OK,
    "STATUS_CODE_ERROR": StatusCode.ERROR,
}
_STATUS_OUT = {StatusCode.UNSET: 0, StatusCode.OK: 1, StatusCode.ERROR: 2}


class _Model(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class AnyValue(_Model):
    string_value: str | None = Field(default=None, alias="stringValue")
    bool_value: bool | None = Field(default=None, alias="boolValue")
    int_value: int | None = Field(default=None, alias="intValue")
    double_value: float | None = Field(default=None, alias="doubleValue")
    array_value: "ArrayValue | None" = Field(default=None, alias="arrayValue")


class ArrayValue(_Model):
    values: list[AnyValue] = Field(default_factory=list[AnyValue])


class KeyValue(_Model):
    key: str
    value: AnyValue = Field(default_factory=AnyValue)


class Status(_Model):
    code: int | str = 0


class OtlpSpan(_Model):
    trace_id: str = Field(alias="traceId")
    span_id: str = Field(alias="spanId")
    parent_span_id: str = Field(default="", alias="parentSpanId")
    name: str
    kind: int | str = 1
    start_time_unix_nano: int = Field(alias="startTimeUnixNano")
    end_time_unix_nano: int = Field(alias="endTimeUnixNano")
    attributes: list[KeyValue] = Field(default_factory=list[KeyValue])
    status: Status = Field(default_factory=Status)


class Scope(_Model):
    name: str = ""
    version: str = ""


class ScopeSpans(_Model):
    scope: Scope = Field(default_factory=Scope)
    spans: list[OtlpSpan] = Field(default_factory=list[OtlpSpan])


class Resource(_Model):
    attributes: list[KeyValue] = Field(default_factory=list[KeyValue])


class ResourceSpans(_Model):
    resource: Resource = Field(default_factory=Resource)
    scope_spans: list[ScopeSpans] = Field(default_factory=list[ScopeSpans], alias="scopeSpans")


class TracesRequest(_Model):
    resource_spans: list[ResourceSpans] = Field(default_factory=list[ResourceSpans], alias="resourceSpans")


def _decode(value: AnyValue) -> AttributeValue | None:
    for scalar in (value.string_value, value.bool_value, value.int_value, value.double_value):
        if scalar is not None:
            return scalar
    if value.array_value is not None:
        items = [v for v in (_decode(x) for x in value.array_value.values) if v is not None]
        return [i for i in items if isinstance(i, str | bool | int | float)]  # type: ignore[return-value]
    return None


def _attributes(pairs: Iterable[KeyValue]) -> dict[str, AttributeValue]:
    return {kv.key: v for kv in pairs if (v := _decode(kv.value)) is not None}


def parse_traces(payload: Mapping[str, Any]) -> list[Span]:
    """Validate an ExportTraceServiceRequest in OTLP/JSON and flatten it into domain spans."""
    request = TracesRequest.model_validate(payload)
    spans: list[Span] = []
    for rs in request.resource_spans:
        resource = _attributes(rs.resource.attributes)
        for ss in rs.scope_spans:
            spans.extend(
                Span(
                    trace_id=s.trace_id.lower(),
                    span_id=s.span_id.lower(),
                    parent_span_id=s.parent_span_id.lower(),
                    name=s.name,
                    scope=ss.scope.name,
                    start_ns=s.start_time_unix_nano,
                    end_ns=s.end_time_unix_nano,
                    attributes=_attributes(s.attributes),
                    resource=resource,
                    status=_STATUS.get(s.status.code, StatusCode.UNSET),
                    kind=s.kind if isinstance(s.kind, int) else _KINDS.get(s.kind, 1),
                )
                for s in ss.spans
            )
    return spans


def _encode(value: AttributeValue) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, str):
        return {"stringValue": value}
    return {"arrayValue": {"values": [_encode(v) for v in value]}}


def encode_attributes(attributes: Attributes) -> list[dict[str, Any]]:
    return [{"key": k, "value": _encode(v)} for k, v in attributes.items()]


def encode_traces(spans: Sequence[Span]) -> dict[str, Any]:
    """Group domain spans back into an OTLP/JSON ExportTraceServiceRequest."""
    groups: dict[tuple[tuple[tuple[str, str], ...], str], list[Span]] = defaultdict(list)
    for span in spans:
        resource_key = tuple(sorted((k, repr(v)) for k, v in span.resource.items()))
        groups[(resource_key, span.scope)].append(span)
    by_resource: dict[tuple[tuple[str, str], ...], list[dict[str, Any]]] = defaultdict(list)
    resources: dict[tuple[tuple[str, str], ...], Attributes] = {}
    for (resource_key, scope), members in groups.items():
        resources[resource_key] = members[0].resource
        by_resource[resource_key].append(
            {"scope": {"name": scope}, "spans": [_span_json(s) for s in members]}
        )
    return {
        "resourceSpans": [
            {"resource": {"attributes": encode_attributes(resources[k])}, "scopeSpans": v}
            for k, v in by_resource.items()
        ]
    }


def _span_json(span: Span) -> dict[str, Any]:
    body: dict[str, Any] = {
        "traceId": span.trace_id,
        "spanId": span.span_id,
        "name": span.name,
        "kind": span.kind,
        "startTimeUnixNano": str(span.start_ns),
        "endTimeUnixNano": str(span.end_ns),
        "attributes": encode_attributes(span.attributes),
        "status": {"code": _STATUS_OUT[span.status]},
    }
    if span.parent_span_id:
        body["parentSpanId"] = span.parent_span_id
    return body


def encode_evaluations(results: Sequence[EvaluationResult], resource: Attributes) -> dict[str, Any]:
    """gen_ai.evaluation.result events as an OTLP/JSON ExportLogsServiceRequest."""
    records = [
        {
            "timeUnixNano": str(r.time_ns),
            "observedTimeUnixNano": str(r.time_ns),
            "eventName": "gen_ai.evaluation.result",
            "severityNumber": 9,
            "severityText": "INFO",
            "body": {"stringValue": r.summary()},
            "traceId": r.trace_id,
            "spanId": r.span_id,
            "attributes": encode_attributes(r.attributes()),
        }
        for r in results
    ]
    return {
        "resourceLogs": [
            {
                "resource": {"attributes": encode_attributes(resource)},
                "scopeLogs": [{"scope": {"name": "beacon"}, "logRecords": records}],
            }
        ]
    }
