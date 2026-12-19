"""Wires `beacon serve` together: settings in, a FastAPI app out."""

import logging
import threading
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from beacon.adapters.judge import OpenAICompatibleJudge
from beacon.adapters.loki import LokiLogStore, loki_store
from beacon.adapters.otlp_http import OtlpHttpSink
from beacon.api.app import create_app
from beacon.application.accept_generations import AcceptGenerations
from beacon.application.record_content import RecordContent
from beacon.application.score_runs import ScoreRuns
from beacon.application.watch_runs import WatchRuns
from beacon.config import RuleSettings, ScoreSettings, ServeSettings, Settings
from beacon.domain.spans import Span

log = logging.getLogger("beacon.serve")


def _check_every_second(runs: WatchRuns, stop: threading.Event) -> None:
    while not stop.wait(1):
        try:
            runs.check()
        except Exception:
            log.exception("checking finished runs failed; trying again")


def _score_until(scores: ScoreRuns, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            scores.score_next(timeout_s=1)
        except Exception:
            log.exception("scoring a run failed; going on with the next")


def _scores(settings: ServeSettings, score: ScoreSettings, store: LokiLogStore) -> ScoreRuns | None:
    if score.rate == 0 or score.base_url is None:
        return None
    if not settings.capture_content:
        log.warning("no run is scored: a judge reads messages, and BEACON_CAPTURE_CONTENT is off")
        return None
    judge = OpenAICompatibleJudge(str(score.base_url), score.api_key.get_secret_value(), score.model)
    sink = OtlpHttpSink(str(Settings().otlp_endpoint))
    return ScoreRuns(
        store, store, judge, sink, rate=score.rate, daily_tokens=score.daily_tokens, clock=time.time_ns
    )


def build_app(
    settings: ServeSettings,
    rules: RuleSettings,
    store: LokiLogStore | None = None,
    score: ScoreSettings | None = None,
) -> FastAPI:
    store = store or loki_store(settings)
    content = RecordContent(store)
    scores = _scores(settings, score or ScoreSettings(), store)
    runs = WatchRuns(store, rules.limits(), time.monotonic, on_finished=scores.offer if scores else None)

    def handle(spans: list[Span]) -> None:
        if settings.capture_content:
            content.record(spans)
        runs.add(spans)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        stop = threading.Event()
        checker = threading.Thread(target=_check_every_second, args=(runs, stop), daemon=True)
        checker.start()
        if scores:
            # a daemon: a run waiting for the judge does not hold up a stop, its tokens stay booked
            threading.Thread(target=_score_until, args=(scores, stop), daemon=True).start()
        yield
        stop.set()
        await run_in_threadpool(checker.join, 10)
        await run_in_threadpool(runs.check, closing=True)

    max_body = settings.serve_max_body_mb * 1024 * 1024
    token = settings.agento11y_token.get_secret_value().strip()
    uploads = AcceptGenerations(OtlpHttpSink(str(Settings().otlp_endpoint))) if token else None
    return create_app(
        handle,
        store.ready,
        max_body_bytes=max_body,
        accept_generations=uploads.accept if uploads else None,
        upload_token=token,
        lifespan=lifespan,
    )
