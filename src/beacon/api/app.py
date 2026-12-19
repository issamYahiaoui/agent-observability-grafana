"""The HTTP side of `beacon serve`: takes normalised spans from the collector, as OTLP/JSON."""

import base64
import json
import logging
import secrets
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict
from typing import cast

import httpx
from fastapi import FastAPI, HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from beacon.adapters.agento11y import read_generation
from beacon.adapters.otlp_json import parse_traces
from beacon.application.accept_generations import Rejected, Result, Upload
from beacon.application.ports import LogStoreError
from beacon.domain.messages import whole_characters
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


def has_token(authorization: str, token: str) -> bool:
    """Whether the header carries `token`: as a bearer token, or as the password with any user name."""
    scheme, _, given = authorization.partition(" ")
    if scheme.lower() == "basic":
        try:
            given = base64.b64decode(given, validate=True).decode().partition(":")[2]
        except ValueError:
            return False
    elif scheme.lower() != "bearer":
        return False
    return secrets.compare_digest(given.strip().encode(), token.encode())


def create_app(
    handle_spans: Callable[[list[Span]], None],
    ready: Callable[[], bool],
    *,
    max_body_bytes: int,
    accept_generations: Callable[[Sequence[Upload | Rejected]], list[Result]] | None = None,
    upload_token: str = "",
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

    if accept_generations and upload_token:
        _add_generation_upload(app, accept_generations, upload_token, max_body_bytes)
    return app


def _add_generation_upload(
    app: FastAPI,
    accept: Callable[[Sequence[Upload | Rejected]], list[Result]],
    token: str,
    max_body_bytes: int,
) -> None:
    """The HTTP upload of Grafana's agento11y SDKs: `ExportGenerations`, in its JSON form."""

    @app.post("/api/v1/generations:export")
    async def export_generations(request: Request) -> dict[str, object]:
        if not has_token(request.headers.get("authorization", ""), token):
            raise HTTPException(401, "missing or wrong token", headers={"WWW-Authenticate": "Bearer"})
        body = await read_body(request, max_body_bytes)
        try:
            sent = json.loads(body)
            if rb"\ud" in body.lower():
                sent = json.loads(whole_characters(json.dumps(sent, ensure_ascii=False)))
        except (ValueError, RecursionError) as err:
            raise HTTPException(400, "not JSON") from err
        generations = (
            cast("dict[str, object]", sent).get("generations", []) if isinstance(sent, dict) else None
        )
        if not isinstance(generations, list):
            raise HTTPException(400, 'expected an object with a "generations" list')
        uploads = [read_generation(raw) for raw in cast("list[object]", generations)]
        try:
            results = await run_in_threadpool(accept, uploads)
        except httpx.HTTPError as err:
            log.warning("the collector did not take %d generations: %s", len(uploads), type(err).__name__)
            raise HTTPException(503, "the collector did not take them", headers={"Retry-After": "5"}) from err
        return {"results": [asdict(result) for result in results]}
