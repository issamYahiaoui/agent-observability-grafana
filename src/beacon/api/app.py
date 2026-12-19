"""The HTTP side of `beacon serve`: takes normalised spans from the collector, as OTLP/JSON."""

import json
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI, HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from beacon.adapters.otlp_json import parse_traces
from beacon.application.ports import LogStoreError
from beacon.domain.spans import Span

log = logging.getLogger("beacon.serve")


async def read_body(request: Request, limit: int) -> bytes:
    """The request body, refused as soon as it passes `limit`, whatever its headers claim."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(413, f"request body is over {limit} bytes")
    return bytes(body)


def create_app(
    handle_spans: Callable[[list[Span]], None],
    ready: Callable[[], bool],
    *,
    max_body_bytes: int,
    lifespan: Callable[[FastAPI], AbstractAsyncContextManager[None]] | None = None,
) -> FastAPI:
    app = FastAPI(title="beacon serve", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> dict[str, str]:
        if not ready():
            raise HTTPException(503, "Loki is not ready")
        return {"status": "ok"}

    @app.post("/v1/traces")
    async def traces(request: Request) -> dict[str, object]:
        if not request.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(415, "send OTLP as JSON: set `encoding: json` on the exporter")
        body = await read_body(request, max_body_bytes)
        try:
            spans = parse_traces(json.loads(body))
        except (ValueError, ValidationError) as err:
            raise HTTPException(400, "not an OTLP/JSON trace export") from err
        try:
            await run_in_threadpool(handle_spans, spans)
        except LogStoreError as err:
            # 503 makes the collector keep the batch and send it again; nothing else would help by waiting.
            if err.retry:
                raise HTTPException(503, str(err), headers={"Retry-After": "5"}) from err
            log.error("dropped %d spans: %s", len(spans), err)
        return {}

    return app
