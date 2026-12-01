import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from beacon.integrations.fastapi import TelemetrySettings, setup_telemetry


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/ask")
    def ask() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        logging.getLogger("agent").info("answering")
        return {"answer": "42"}

    return app


def test_enabled_exports_request_spans_and_logs_with_the_same_trace_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    spans, logs = InMemorySpanExporter(), InMemoryLogRecordExporter()
    app = _app()
    settings = TelemetrySettings.model_validate(
        {"BEACON_TELEMETRY_ENABLED": True, "OTEL_SERVICE_NAME": "svc"}
    )
    telemetry = setup_telemetry(app, settings, span_exporter=spans, log_exporter=logs)
    try:
        # starlette's TestClient is untyped when httpx2 is absent
        assert TestClient(app).get("/ask").json() == {"answer": "42"}  # pyright: ignore[reportUnknownMemberType]
        assert telemetry.tracer_provider is not None
        telemetry.tracer_provider.force_flush()
        assert telemetry.logger_provider is not None
        telemetry.logger_provider.force_flush()
    finally:
        telemetry.shutdown()
    server = next(s for s in spans.get_finished_spans() if s.name == "GET /ask")
    assert server.context is not None
    trace_id = f"{server.context.trace_id:032x}"
    assert server.resource.attributes["service.name"] == "svc"
    line = next(json.loads(x) for x in capsys.readouterr().out.splitlines() if "answering" in x)
    assert line["trace_id"] == trace_id
    exported = [r for r in logs.get_finished_logs() if r.log_record.body == "answering"]
    assert exported
    assert f"{exported[0].log_record.trace_id:032x}" == trace_id


def test_disabled_logs_json_without_exporting(capsys: pytest.CaptureFixture[str]) -> None:
    app = _app()
    telemetry = setup_telemetry(app, TelemetrySettings.model_validate({"BEACON_TELEMETRY_ENABLED": False}))
    try:
        TestClient(app).get("/ask")  # pyright: ignore[reportUnknownMemberType]
    finally:
        telemetry.shutdown()
    assert telemetry.tracer_provider is None
    line = next(json.loads(x) for x in capsys.readouterr().out.splitlines() if "answering" in x)
    assert (line["level"], line["logger"], line["message"]) == ("info", "agent", "answering")
