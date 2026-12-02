// Record one Vercel AI SDK call with a tool round trip, using MockLanguageModelV4.
//   legacy, modern: generateText (doGenerate) with LegacyOpenTelemetry or OpenTelemetry
//   stream: streamText (doStream) with LegacyOpenTelemetry; the mock stream waits 40 ms before
//           its first chunk, so the fixture carries a realistic ai.response.msToFirstChunk
// Usage: tsx src/vercel-ai.ts <legacy|modern|stream> <out.json>
import { LegacyOpenTelemetry, OpenTelemetry } from '@ai-sdk/otel';
import { generateText, simulateReadableStream, stepCountIs, streamText, tool } from 'ai';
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

type Turn = typeof toolTurn | typeof answerTurn;

// The same turn as a provider stream: metadata, content parts, then finish with usage.
function streamOf(turn: Turn) {
  const parts = turn.content.flatMap((part) =>
    part.type === 'text'
      ? [
          { type: 'text-start' as const, id: 't1' },
          ...part.text.split(' ').map((word, i) => ({ type: 'text-delta' as const, id: 't1', delta: i ? ` ${word}` : word })),
          { type: 'text-end' as const, id: 't1' },
        ]
      : [part],
  );
  return {
    stream: simulateReadableStream({
      chunks: [
        { type: 'stream-start' as const, warnings: [] },
        { type: 'response-metadata' as const, ...turn.response },
        ...parts,
        { type: 'finish' as const, usage: turn.usage, finishReason: turn.finishReason },
      ],
      initialDelayInMs: 40,
      chunkDelayInMs: 5,
    }),
  };
}

const tools = {
  getWeather: tool({
    description: 'Return the weather for a city.',
    inputSchema: z.object({ city: z.string() }),
    execute: async ({ city }) => `Sunny in ${city}`,
  }),
};

async function main(flavour: string, out: string): Promise<void> {
  const recorder = createRecorder('weather-agent');
  const tracer = recorder.provider.getTracer('ai');
  const integration =
    flavour === 'modern' ? new OpenTelemetry({ tracer }) : new LegacyOpenTelemetry({ tracer });
  const telemetry = { functionId: 'weather_agent', recordInputs: false, recordOutputs: false, integrations: [integration] };
  const call = { tools, stopWhen: stepCountIs(3), prompt: 'What is the weather in Lisbon?', telemetry };
  if (flavour === 'stream') {
    const next = mockValues(streamOf(toolTurn), streamOf(answerTurn));
    const result = streamText({
      model: new MockLanguageModelV4({ provider: 'openai.chat', modelId: 'gpt-4o-mini', doStream: async () => next() }),
      ...call,
    });
    await result.consumeStream();
  } else {
    const next = mockValues(toolTurn, answerTurn);
    await generateText({
      model: new MockLanguageModelV4({ provider: 'openai.chat', modelId: 'gpt-4o-mini', doGenerate: async () => next() }),
      ...call,
    });
  }
  await recorder.write(out);
}

const [flavour = 'legacy', out = 'out.json'] = process.argv.slice(2);
await main(flavour, out);
