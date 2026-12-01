// Record one Vercel AI SDK generateText call with a tool round trip, using MockLanguageModelV4.
// Usage: tsx src/vercel-ai.ts <legacy|modern> <out.json>
import { LegacyOpenTelemetry, OpenTelemetry } from '@ai-sdk/otel';
import { generateText, stepCountIs, tool } from 'ai';
import { MockLanguageModelV4, mockValues } from 'ai/test';
import { z } from 'zod';
import { createRecorder } from './otlp.js';

const usage = (input: number, output: number, cached: number) => ({
  inputTokens: { total: input, noCache: input - cached, cacheRead: cached, cacheWrite: undefined },
  outputTokens: { total: output, text: output, reasoning: undefined },
});

const toolTurn = {
  content: [
    { type: 'tool-call' as const, toolCallId: 'call_1', toolName: 'getWeather', input: '{"city":"Lisbon"}' },
  ],
  finishReason: { unified: 'tool-calls' as const, raw: 'tool_calls' },
  usage: usage(120, 18, 0),
  warnings: [],
  response: { id: 'resp_1', modelId: 'gpt-4o-mini', timestamp: new Date(0) },
};

const answerTurn = {
  content: [{ type: 'text' as const, text: 'It is sunny in Lisbon.' }],
  finishReason: { unified: 'stop' as const, raw: 'stop' },
  usage: usage(160, 24, 96),
  warnings: [],
  response: { id: 'resp_2', modelId: 'gpt-4o-mini', timestamp: new Date(0) },
};

async function main(flavour: string, out: string): Promise<void> {
  const recorder = createRecorder('weather-agent');
  const tracer = recorder.provider.getTracer('ai');
  const integration =
    flavour === 'legacy' ? new LegacyOpenTelemetry({ tracer }) : new OpenTelemetry({ tracer });
  const next = mockValues(toolTurn, answerTurn);
  await generateText({
    model: new MockLanguageModelV4({ provider: 'openai.chat', modelId: 'gpt-4o-mini', doGenerate: async () => next() }),
    tools: {
      getWeather: tool({
        description: 'Return the weather for a city.',
        inputSchema: z.object({ city: z.string() }),
        execute: async ({ city }) => `Sunny in ${city}`,
      }),
    },
    stopWhen: stepCountIs(3),
    prompt: 'What is the weather in Lisbon?',
    telemetry: { functionId: 'weather_agent', recordInputs: false, recordOutputs: false, integrations: [integration] },
  });
  await recorder.write(out);
}

const [flavour = 'legacy', out = 'out.json'] = process.argv.slice(2);
await main(flavour, out);
