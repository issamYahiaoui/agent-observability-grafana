import 'reflect-metadata';
import { Controller, Get, Logger, Module } from '@nestjs/common';
import { InMemoryLogRecordExporter } from '@opentelemetry/sdk-logs';
import { InMemorySpanExporter } from '@opentelemetry/sdk-trace';
import request from 'supertest';
import { describe, expect, it } from 'vitest';
import { createTracedApp, readTelemetryConfig, TraceJsonLogger } from '../src/index.js';

@Controller()
class AskController {
  private readonly logger = new Logger('agent');

  @Get('ask')
  ask(): { answer: string } {
    this.logger.log('answering');
    return { answer: '42' };
  }
}

@Module({ controllers: [AskController] })
class AppModule {}

describe('readTelemetryConfig', () => {
  it('is off by default and validates the endpoint', () => {
    expect(readTelemetryConfig({}).BEACON_TELEMETRY_ENABLED).toBe(false);
    expect(() => readTelemetryConfig({ OTEL_EXPORTER_OTLP_ENDPOINT: 'not a url' })).toThrow();
  });
});

describe('TraceJsonLogger', () => {
  it('writes JSON lines and drops records below the level', () => {
    const lines: string[] = [];
    const logger = new TraceJsonLogger('warn', (l) => lines.push(l));
    logger.log('hidden');
    logger.warn('shown', 'Scope');
    expect(lines.map((l) => JSON.parse(l) as Record<string, unknown>)).toMatchObject([
      { level: 'warn', logger: 'Scope', message: 'shown' },
    ]);
  });
});

describe('createTracedApp', () => {
  it('exports request spans and logs that share the trace id', async () => {
    const spans = new InMemorySpanExporter();
    const logs = new InMemoryLogRecordExporter();
    const lines: string[] = [];
    const write = process.stdout.write.bind(process.stdout);
    process.stdout.write = (chunk: string) => {
      lines.push(chunk);
      return true;
    };
    const { app, telemetry } = await createTracedApp(AppModule, {
      env: { BEACON_TELEMETRY_ENABLED: 'true', OTEL_SERVICE_NAME: 'nest-agent' },
      exporters: { spans, logs },
    });
    try {
      await app.init();
      const res = await request(app.getHttpServer() as Parameters<typeof request>[0]).get('/ask');
      expect(res.body).toEqual({ answer: '42' });
      await telemetry.flush();
    } finally {
      process.stdout.write = write;
    }
    const line = lines
      .map((l) => JSON.parse(l) as Record<string, string>)
      .find((l) => l.message === 'answering');
    expect(line?.trace_id).toMatch(/^[0-9a-f]{32}$/);
    const traceIds = spans.getFinishedSpans().map((s) => s.spanContext().traceId);
    expect(traceIds).toContain(line?.trace_id);
    const server = spans
      .getFinishedSpans()
      .find((s) => s.spanContext().traceId === line?.trace_id && !s.parentSpanContext);
    expect(server?.resource.attributes['service.name']).toBe('nest-agent');
    expect(logs.getFinishedLogRecords().some((r) => r.body === 'answering')).toBe(true);
    await app.close();
  });
});
