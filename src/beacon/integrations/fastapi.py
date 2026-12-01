"""One call to wire a FastAPI agent service to Beacon.

    from beacon.integrations.fastapi import setup_telemetry
    setup_telemetry(app)

Always: JSON logs on stdout that carry the current trace and span ids. When
BEACON_TELEMETRY_ENABLED=true (the compose `obs` profile is up): OTLP/HTTP export of traces and
logs to the Beacon collector, a global tracer provider that agent SDKs (Pydantic AI, LiveKit
Agents, Pipecat, OpenInference instrumentations) pick up, and FastAPI request spans.
Needs the `fastapi` extra: `pip install beacon-otel[fastapi]`.
"""

import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.logging.handler import (  # pyright: ignore[reportMissingTypeStubs]
    LoggingHandler,
)
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor, LogRecordExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from pydantic import AliasChoices, Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class TelemetrySettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = Field(default=False, validation_alias="BEACON_TELEMETRY_ENABLED")
    service_name: str = Field(default="agent-service", validation_alias="OTEL_SERVICE_NAME")
    otlp_endpoint: HttpUrl = Field(
        default=HttpUrl("http://localhost:4318"),
        validation_alias=AliasChoices("OTEL_EXPORTER_OTLP_ENDPOINT", "BEACON_OTLP_ENDPOINT"),
    )
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")


class TraceJsonFormatter(logging.Formatter):
    """One JSON object per line with the active trace and span ids, so Loki joins logs to traces."""

    def format(self, record: logging.LogRecord) -> str:
        ctx = trace.get_current_span().get_span_context()
        body: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if ctx.is_valid:
            body["trace_id"] = f"{ctx.trace_id:032x}"
            body["span_id"] = f"{ctx.span_id:016x}"
        if record.exc_info:
            body["exception"] = self.formatException(record.exc_info)
        return json.dumps(body)


@dataclass
class Telemetry:
    settings: TelemetrySettings
    tracer_provider: TracerProvider | None = None
    logger_provider: LoggerProvider | None = None
    handlers: list[logging.Handler] = field(default_factory=list[logging.Handler])

    def shutdown(self) -> None:
        root = logging.getLogger()
        for handler in self.handlers:
            root.removeHandler(handler)
        if self.tracer_provider:
            self.tracer_provider.shutdown()
        if self.logger_provider:
            self.logger_provider.shutdown()


def setup_telemetry(
    app: FastAPI,
    settings: TelemetrySettings | None = None,
    *,
    span_exporter: SpanExporter | None = None,
    log_exporter: LogRecordExporter | None = None,
) -> Telemetry:
    """Configure logs and, when enabled, OTLP export for `app`. Exporters can be swapped in tests."""
    settings = settings or TelemetrySettings()
    root = logging.getLogger()
    root.setLevel(settings.log_level.upper())
    stdout = logging.StreamHandler(sys.stdout)
    stdout.setFormatter(TraceJsonFormatter())
    root.addHandler(stdout)
    telemetry = Telemetry(settings, handlers=[stdout])
    if not settings.enabled:
        return telemetry

    base = str(settings.otlp_endpoint).rstrip("/")
    resource = Resource.create({"service.name": settings.service_name})
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(span_exporter or OTLPSpanExporter(endpoint=f"{base}/v1/traces"))
    )
    trace.set_tracer_provider(tracer_provider)
    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(log_exporter or OTLPLogExporter(endpoint=f"{base}/v1/logs"))
    )
    set_logger_provider(logger_provider)
    otlp = LoggingHandler(logger_provider=logger_provider)
    root.addHandler(otlp)
    FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider)
    telemetry.tracer_provider = tracer_provider
    telemetry.logger_provider = logger_provider
    telemetry.handlers.append(otlp)
    return telemetry
