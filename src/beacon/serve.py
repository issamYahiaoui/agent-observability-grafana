"""Wires `beacon serve` together: settings in, a FastAPI app out."""

from fastapi import FastAPI

from beacon.adapters.loki import LokiLogStore
from beacon.api.app import create_app
from beacon.application.record_content import RecordContent
from beacon.config import ServeSettings
from beacon.domain.spans import Span


def build_app(settings: ServeSettings) -> FastAPI:
    auth = (settings.loki_username, settings.loki_password.get_secret_value())
    store = LokiLogStore(
        str(settings.loki_url), tenant=settings.loki_tenant, auth=auth if settings.loki_username else None
    )
    content = RecordContent(store)

    def handle(spans: list[Span]) -> None:
        if settings.capture_content:
            content.record(spans)

    return create_app(handle, store.ready, max_body_bytes=settings.serve_max_body_mb * 1024 * 1024)
