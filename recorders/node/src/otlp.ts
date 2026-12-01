// Capture finished spans in memory and write them as an OTLP/JSON ExportTraceServiceRequest.
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
import { JsonTraceSerializer } from '@opentelemetry/otlp-transformer';
import { resourceFromAttributes } from '@opentelemetry/resources';
import {
  BasicTracerProvider,
  InMemorySpanExporter,
  SimpleSpanProcessor,
} from '@opentelemetry/sdk-trace-base';

export function createRecorder(serviceName: string) {
  const exporter = new InMemorySpanExporter();
  const provider = new BasicTracerProvider({
    resource: resourceFromAttributes({ 'service.name': serviceName }),
    spanProcessors: [new SimpleSpanProcessor(exporter)],
  });
  return {
    provider,
    async write(out: string): Promise<void> {
      await provider.forceFlush();
      const spans = exporter.getFinishedSpans();
      const bytes = JsonTraceSerializer.serializeRequest(spans);
      if (!bytes) throw new Error('serialiser returned no bytes');
      mkdirSync(dirname(out), { recursive: true });
      const body: unknown = JSON.parse(new TextDecoder().decode(bytes));
      writeFileSync(out, `${JSON.stringify(body, null, 2)}\n`);
      console.log(`wrote ${spans.length} spans to ${out}`);
    },
  };
}
