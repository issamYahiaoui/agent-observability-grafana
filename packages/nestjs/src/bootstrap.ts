import type { INestApplication } from '@nestjs/common';
import { NestFactory } from '@nestjs/core';
import { TraceJsonLogger } from './logger.js';
import { startTelemetry, type Exporters, type Telemetry } from './telemetry.js';

export interface TracedApp {
  app: INestApplication;
  telemetry: Telemetry;
  logger: TraceJsonLogger;
}

/**
 * One call for a NestJS agent service: starts telemetry, creates the app with a JSON logger that
 * carries trace ids, and flushes telemetry when the app closes.
 *
 *   const { app } = await createTracedApp(AppModule);
 *   await app.listen(3000);
 */
export async function createTracedApp(
  module: Parameters<typeof NestFactory.create>[0],
  options: { env?: NodeJS.ProcessEnv; exporters?: Exporters } = {},
): Promise<TracedApp> {
  const telemetry = startTelemetry(options.env, options.exporters);
  const logger = new TraceJsonLogger(telemetry.config.LOG_LEVEL);
  // NestApplicationOptions is declared as a class but Nest documents passing a plain object.
  // eslint-disable-next-line @typescript-eslint/no-unsafe-class-instance-assignment
  const app = await NestFactory.create(module, { bufferLogs: true });
  app.useLogger(logger);
  const close = app.close.bind(app);
  app.close = async () => {
    await close();
    await telemetry.shutdown();
  };
  return { app, telemetry, logger };
}
