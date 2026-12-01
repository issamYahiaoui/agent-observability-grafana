import { logs, SeverityNumber, trace, type Logger } from '@opentelemetry/api';
import type { LoggerService } from '@nestjs/common';

type Level = 'debug' | 'info' | 'warn' | 'error';
const ORDER: Record<Level, number> = { debug: 0, info: 1, warn: 2, error: 3 };
const SEVERITY: Record<Level, SeverityNumber> = {
  debug: SeverityNumber.DEBUG,
  info: SeverityNumber.INFO,
  warn: SeverityNumber.WARN,
  error: SeverityNumber.ERROR,
};

export type LineWriter = (line: string) => void;

/**
 * Nest logger that writes one JSON object per line with the active trace and span ids, and
 * forwards each record to the OpenTelemetry logs API (a no-op until telemetry is started).
 */
export class TraceJsonLogger implements LoggerService {
  private readonly otel: Logger;

  constructor(
    private readonly minLevel: Level = 'info',
    private readonly write: LineWriter = (line) => process.stdout.write(`${line}\n`),
  ) {
    this.otel = logs.getLogger('beacon-nestjs');
  }

  log(message: unknown, ...context: unknown[]): void {
    this.emit('info', message, context);
  }
  error(message: unknown, ...context: unknown[]): void {
    this.emit('error', message, context);
  }
  warn(message: unknown, ...context: unknown[]): void {
    this.emit('warn', message, context);
  }
  debug(message: unknown, ...context: unknown[]): void {
    this.emit('debug', message, context);
  }
  verbose(message: unknown, ...context: unknown[]): void {
    this.emit('debug', message, context);
  }

  private emit(level: Level, message: unknown, context: unknown[]): void {
    if (ORDER[level] < ORDER[this.minLevel]) return;
    const span = trace.getActiveSpan()?.spanContext();
    const scope = context.length > 0 ? context[context.length - 1] : undefined;
    const text = typeof message === 'string' ? message : JSON.stringify(message);
    const line: Record<string, unknown> = {
      time: new Date().toISOString(),
      level,
      logger: typeof scope === 'string' ? scope : 'nest',
      message: text,
    };
    if (span && trace.isSpanContextValid(span)) {
      line.trace_id = span.traceId;
      line.span_id = span.spanId;
    }
    this.write(JSON.stringify(line));
    this.otel.emit({
      severityNumber: SEVERITY[level],
      severityText: level.toUpperCase(),
      body: text,
      attributes: { 'log.logger': String(line.logger) },
    });
  }
}
