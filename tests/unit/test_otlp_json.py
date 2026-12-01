import json
from pathlib import Path
from typing import Any

from beacon.adapters.otlp_json import encode_evaluations, encode_traces, parse_traces
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.spans import StatusCode

ROOT = Path(__file__).resolve().parents[2]


def test_every_fixture_round_trips() -> None:
    for path in sorted((ROOT / "fixtures").glob("*/input.json")):
        spans = parse_traces(json.loads(path.read_text()))
        assert spans, path
        assert parse_traces(encode_traces(spans)) == spans, path


def test_values_are_decoded_to_python_types() -> None:
    body: dict[str, Any] = {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "s"}}]},
                "scopeSpans": [
                    {
                        "scope": {"name": "x"},
                        "spans": [
                            {
                                "traceId": "AB" * 16,
                                "spanId": "CD" * 8,
                                "name": "n",
                                "kind": "SPAN_KIND_CLIENT",
                                "startTimeUnixNano": "1",
                                "endTimeUnixNano": "2",
                                "status": {"code": "STATUS_CODE_ERROR"},
                                "attributes": [
                                    {"key": "i", "value": {"intValue": "42"}},
                                    {"key": "d", "value": {"doubleValue": 0.5}},
                                    {"key": "b", "value": {"boolValue": True}},
                                    {
                                        "key": "a",
                                        "value": {"arrayValue": {"values": [{"stringValue": "stop"}]}},
                                    },
                                    {"key": "empty", "value": {}},
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    }
    (s,) = parse_traces(body)
    assert s.attributes == {"i": 42, "d": 0.5, "b": True, "a": ["stop"]}
    assert (s.trace_id, s.kind, s.status, s.resource) == (
        "ab" * 16,
        3,
        StatusCode.ERROR,
        {"service.name": "s"},
    )


def test_evaluations_are_encoded_as_events_with_the_commit() -> None:
    result = EvaluationResult("task_success", 0.9, "1" * 32, "2" * 16, "abc123", 5, label="pass")
    body = encode_evaluations([result], {"service.name": "evals"})
    record = body["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]
    attrs = {a["key"]: a["value"] for a in record["attributes"]}
    assert record["eventName"] == "gen_ai.evaluation.result"
    assert record["body"] == {"stringValue": "gen_ai.evaluation.result task_success=0.9 (pass) @ abc123"}
    assert attrs["gen_ai.evaluation.score.value"] == {"doubleValue": 0.9}
    assert attrs["vcs.ref.head.revision"] == {"stringValue": "abc123"}
    assert attrs["gen_ai.evaluation.score.label"] == {"stringValue": "pass"}
