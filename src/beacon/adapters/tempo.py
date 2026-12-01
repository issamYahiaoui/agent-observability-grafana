"""Finds agent runs in Grafana Tempo through its HTTP API (TraceQL search, then trace by id)."""

import base64
import binascii
import time
from collections.abc import Callable
from typing import Any

import httpx

from beacon.adapters.otlp_json import parse_traces
from beacon.domain.spans import Span

AGENT_RUNS = '{ span.gen_ai.operation.name = "invoke_agent" }'


def _hex_id(value: str, size: int) -> str:
    """Tempo may return ids as hex or as protobuf-JSON base64; the domain uses hex."""
    if len(value) == size * 2:
        try:
            int(value, 16)
            return value.lower()
        except ValueError:
            pass
    try:
        return base64.b64decode(value, validate=True).hex()
    except (binascii.Error, ValueError):
        return value.lower()


def _normalise_ids(trace: dict[str, Any]) -> dict[str, Any]:
    for rs in trace.get("resourceSpans", []):
        for ss in rs.get("scopeSpans", []):
            for span in ss.get("spans", []):
                span["traceId"] = _hex_id(span.get("traceId", ""), 16)
                span["spanId"] = _hex_id(span.get("spanId", ""), 8)
                if span.get("parentSpanId"):
                    span["parentSpanId"] = _hex_id(span["parentSpanId"], 8)
    return trace


class TempoTraceSource:
    def __init__(
        self, base_url: str, client: httpx.Client | None = None, clock: Callable[[], float] = time.time
    ) -> None:
        self._base = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=15)
        self._clock = clock

    def agent_runs(self, since_s: int, limit: int) -> list[list[Span]]:
        end = int(self._clock())
        found = self._client.get(
            f"{self._base}/api/search",
            params={"q": AGENT_RUNS, "limit": limit, "start": end - since_s, "end": end},
        )
        found.raise_for_status()
        runs: list[list[Span]] = []
        for hit in found.json().get("traces", []):
            got = self._client.get(f"{self._base}/api/v2/traces/{hit['traceID']}")
            got.raise_for_status()
            body = got.json()
            runs.append(parse_traces(_normalise_ids(body.get("trace", body))))
        return runs
