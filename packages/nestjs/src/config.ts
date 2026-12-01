import { z } from 'zod';

/** Environment the helper reads, validated with Zod. Telemetry is off unless switched on. */
export const telemetryEnvSchema = z.object({
  BEACON_TELEMETRY_ENABLED: z
    .enum(['true', 'false', '1', '0'])
    .default('false')
    .transform((v) => v === 'true' || v === '1'),
  OTEL_SERVICE_NAME: z.string().min(1).default('agent-service'),
  OTEL_EXPORTER_OTLP_ENDPOINT: z.url().default('http://localhost:4318'),
  LOG_LEVEL: z.enum(['debug', 'info', 'warn', 'error']).default('info'),
});

export type TelemetryConfig = z.infer<typeof telemetryEnvSchema>;

export function readTelemetryConfig(env: NodeJS.ProcessEnv = process.env): TelemetryConfig {
  return telemetryEnvSchema.parse(env);
}
