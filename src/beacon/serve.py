"""Wires `beacon serve` together: settings in, a FastAPI app out."""

import logging
import threading
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from beacon.adapters.loki import LokiLogStore, loki_store
from beacon.api.app import create_app
from beacon.application.record_content import RecordContent
from beacon.application.watch_runs import WatchRuns
from beacon.config import RuleSettings, ServeSettings
from beacon.domain.spans import Span

log = logging.getLogger("beacon.serve")


def _check_every_second(runs: WatchRuns, stop: threading.Event) -> None:
    while not stop.wait(1):
        try:
            runs.check()
        except Exception:
            log.exception("checking finished runs failed; trying again")


def build_app(settings: ServeSettings, rules: RuleSettings, store: LokiLogStore | None = None) -> FastAPI:
    store = store or loki_store(settings)
    content = RecordContent(store)
    runs = WatchRuns(store, rules.limits(), time.monotonic)

    def handle(spans: list[Span]) -> None:
        if settings.capture_content:
            content.record(spans)
        runs.add(spans)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        stop = threading.Event()
        checker = threading.Thread(target=_check_every_second, args=(runs, stop), daemon=True)
        checker.start()
        yield
        stop.set()
        await run_in_threadpool(checker.join, 10)
        await run_in_threadpool(runs.check, closing=True)

    max_body = settings.serve_max_body_mb * 1024 * 1024
    return create_app(handle, store.ready, max_body_bytes=max_body, lifespan=lifespan)
