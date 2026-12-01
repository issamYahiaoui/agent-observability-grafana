"""Sends telemetry to an OTLP/HTTP endpoint (the Beacon collector) as JSON."""

from collections.abc import Sequence

import httpx

from beacon.adapters.otlp_json import encode_evaluations, encode_traces
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.spans import Attributes, Span


class OtlpHttpSink:
    def __init__(self, endpoint: str, client: httpx.Client | None = None) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._client = client or httpx.Client(timeout=10)

    def send_traces(self, spans: Sequence[Span]) -> None:
        if spans:
            self._client.post(f"{self._endpoint}/v1/traces", json=encode_traces(spans)).raise_for_status()

    def send_evaluations(self, results: Sequence[EvaluationResult], resource: Attributes) -> None:
        if results:
            body = encode_evaluations(results, resource)
            self._client.post(f"{self._endpoint}/v1/logs", json=body).raise_for_status()
