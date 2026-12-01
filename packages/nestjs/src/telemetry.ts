import { HttpInstrumentation } from '@opentelemetry/instrumentation-http';
import { NestInstrumentation } from '@opentelemetry/instrumentation-nestjs-core';
import { OTLPLogExporter } from '@opentelemetry/exporter-logs-otlp-http';
import { OTLPTraceExporter } from '@opentelemetry/exporter-trace-otlp-http';
import { resourceFromAttributes } from '@opentelemetry/resources';
import { BatchLogRecordProcessor, type LogRecordExporter } from '@opentelemetry/sdk-logs';
import { NodeSDK } from '@opentelemetry/sdk-node';
import { BatchSpanProcessor, type SpanExporter } from '@opentelemetry/sdk-trace';
import { readTelemetryConfig, type TelemetryConfig } from './config.js';

export interface Exporters {
  spans?: SpanExporter;
  logs?: LogRecordExporter;
}

export interface Telemetry {
  config: TelemetryConfig;
  enabled: boolean;
  /** Export everything buffered so far. */
  flush(): Promise<void>;
  shutdown(): Promise<void>;
}

/**
 * Start OpenTelemetry for this process: OTLP/HTTP traces and logs to the Beacon collector, plus
 * HTTP and Nest instrumentation. Call it before Nest modules are loaded. Does nothing unless
 * BEACON_TELEMETRY_ENABLED is true.
 */
export function startTelemetry(env: NodeJS.ProcessEnv = process.env, exporters: Exporters = {}): Telemetry {
  const config = readTelemetryConfig(env);
  if (!config.BEACON_TELEMETRY_ENABLED) {
    const done = (): Promise<void> => Promise.resolve();
    return { config, enabled: false, flush: done, shutdown: done };
  }
  const base = config.OTEL_EXPORTER_OTLP_ENDPOINT.replace(/\/$/, '');
  const spans = new BatchSpanProcessor({
    exporter: exporters.spans ?? new OTLPTraceExporter({ url: `${base}/v1/traces` }),
  });
  const logs = new BatchLogRecordProcessor({
    exporter: exporters.logs ?? new OTLPLogExporter({ url: `${base}/v1/logs` }),
  });
  const sdk = new NodeSDK({
    resource: resourceFromAttributes({ 'service.name': config.OTEL_SERVICE_NAME }),
    spanProcessors: [spans],
    logRecordProcessors: [logs],
    instrumentations: [new HttpInstrumentation(), new NestInstrumentation()],
  });
  sdk.start();
  return {
    config,
    enabled: true,
    flush: async () => {
      await Promise.all([spans.forceFlush(), logs.forceFlush()]);
    },
    shutdown: () => sdk.shutdown(),
  };
}
