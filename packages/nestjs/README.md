# beacon-nestjs

One call to wire a NestJS agent service to the Beacon collector.

```ts
import 'reflect-metadata';
import { createTracedApp } from 'beacon-nestjs';
import { AppModule } from './app.module';

const { app } = await createTracedApp(AppModule);
await app.listen(3000);
```

- Logs: every Nest log line is JSON on stdout with `trace_id` and `span_id` when a span is active.
- With `BEACON_TELEMETRY_ENABLED=true`: OTLP/HTTP traces and logs to `OTEL_EXPORTER_OTLP_ENDPOINT`
  (default `http://localhost:4318`, the Beacon collector), HTTP and Nest instrumentation, and a
  global tracer provider that the Vercel AI SDK's `@ai-sdk/otel` integration and OpenInference
  instrumentations pick up.
- Configuration is read from the environment and validated with Zod (`telemetryEnvSchema`).

| Variable                      | Default                 |
| ----------------------------- | ----------------------- |
| `BEACON_TELEMETRY_ENABLED`    | `false`                 |
| `OTEL_SERVICE_NAME`           | `agent-service`         |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4318` |
| `LOG_LEVEL`                   | `info`                  |

`pnpm test` runs a Nest app in-process with in-memory exporters and checks that the request span
and the log line share a trace id.
