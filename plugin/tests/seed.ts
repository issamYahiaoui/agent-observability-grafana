/**
 * Sends one known conversation through the real collector: spans as an SDK would send them, and message
 * lines in the shape Beacon stores in Loki. The expected totals are exported next to the data they follow from.
 */
import { randomBytes } from 'node:crypto';

const OTLP = process.env.BEACON_OTLP_URL || 'http://localhost:4318';

const hex = (bytes: number) => randomBytes(bytes).toString('hex');
const nanos = (ms: number) => `${Math.round(ms)}000000`;

type Value = string | number;

const attributes = (values: Record<string, Value>) =>
  Object.entries(values).map(([key, value]) => ({
    key,
    value:
      typeof value === 'string'
        ? { stringValue: value }
        : Number.isInteger(value)
          ? { intValue: value }
          : { doubleValue: value },
  }));

async function post(path: string, body: unknown) {
  const response = await fetch(`${OTLP}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    throw new Error(`${path}: ${response.status} ${await response.text()}`);
  }
}

interface SeedSpan {
  traceId: string;
  spanId: string;
  parentSpanId?: string;
  name: string;
  start: number;
  end: number;
  values: Record<string, Value>;
  failed?: string;
}

const sendSpans = (service: string, spans: SeedSpan[]) =>
  post('/v1/traces', {
    resourceSpans: [
      {
        resource: { attributes: attributes({ 'service.name': service }) },
        scopeSpans: [
          {
            scope: { name: 'beacon-test' },
            spans: spans.map(({ start, end, values, failed, ...span }) => ({
              ...span,
              kind: 1,
              startTimeUnixNano: nanos(start),
              endTimeUnixNano: nanos(end),
              attributes: attributes(values),
              status: failed ? { code: 2, message: failed } : {},
            })),
          },
        ],
      },
    ],
  });

interface SeedLine {
  span: SeedSpan;
  conversation: string;
  part?: number;
  parts?: number;
  id?: string;
  kind: string;
  role: string;
  direction: 'input' | 'output';
  seq: number;
  content: string;
  tool?: string;
  call_id?: string;
  omitted?: string;
}

const sendLines = (lines: SeedLine[]) =>
  post('/v1/logs', {
    resourceLogs: [
      {
        resource: { attributes: attributes({ 'service.name': 'beacon-content' }) },
        scopeLogs: [
          {
            logRecords: lines.map(({ span, conversation, part = 0, parts = 1, id = hex(8), ...body }) => ({
              timeUnixNano: nanos(span.end),
              observedTimeUnixNano: nanos(span.end),
              traceId: span.traceId,
              spanId: span.spanId,
              attributes: attributes({
                conversation_id: conversation,
                agent: 'support_agent',
                id,
                part: String(part),
                parts: String(parts),
              }),
              body: { stringValue: JSON.stringify({ v: 1, id, tool: '', call_id: '', omitted: '', ...body }) },
            })),
          },
        ],
      },
    ],
  });

/** A judge's answer about a run, as `beacon serve` sends it. */
const sendScore = ({ traceId, spanId, end }: SeedSpan, name: string, value: number, explanation: string) =>
  post('/v1/logs', {
    resourceLogs: [
      {
        resource: { attributes: attributes({ 'service.name': 'beacon-scores' }) },
        scopeLogs: [
          {
            logRecords: [
              {
                timeUnixNano: nanos(end),
                observedTimeUnixNano: nanos(end),
                eventName: 'gen_ai.evaluation.result',
                traceId,
                spanId,
                attributes: attributes({
                  'gen_ai.evaluation.name': name,
                  'gen_ai.evaluation.score.value': value,
                  'gen_ai.evaluation.score.label': value ? 'pass' : 'fail',
                  'gen_ai.evaluation.explanation': explanation,
                  'beacon.evaluation.model': 'test-judge',
                }),
                body: { stringValue: name },
              },
            ],
          },
        ],
      },
    ],
  });

export const ATTACK =
  '<img src=x onerror="window.__beaconXss=1"><script>window.__beaconXss=1</script> Where is my refund?';
export const LONG_ANSWER = `Your refund is on its way. ${'It should arrive within five days. '.repeat(400)}Goodbye.`;

export interface Seeded {
  conversation: string;
  firstTrace: string;
  secondTrace: string;
  failedSpan: string;
  loopTrace: string;
}

/** What the pages must show for the seeded conversation. Prices come from collector/prices.json. */
export const EXPECTED = {
  runs: '2',
  duration: '14.0 s',
  tokens: '6,600',
  // gpt-4o-mini: 4,000 in at $0.15 and 600 out at $0.60 per million. gpt-4o: 1,600 in at $2.50, 400 out at $10.
  cost: '$0.0090',
  errors: '1 failed',
};

/** An agent without a conversation id that makes the same call three times, so that Beacon finds a loop. */
async function seedLoop(): Promise<string> {
  const traceId = hex(16);
  const start = Date.now() - 30_000;
  const step = (name: string, from: number, to: number, values: Record<string, Value>, parentSpanId?: string) => ({
    traceId,
    spanId: hex(8),
    parentSpanId,
    name,
    start: start + from,
    end: start + to,
    values,
  });
  const run = step('invoke_agent loop_agent', 0, 4000, {
    'gen_ai.operation.name': 'invoke_agent',
    'gen_ai.agent.name': 'loop_agent',
  });
  const call = {
    'gen_ai.operation.name': 'execute_tool',
    'gen_ai.tool.name': 'check_status',
    'gen_ai.tool.call.arguments': '{"order":"A-7"}',
  };
  const calls = [0, 1, 2].map((i) =>
    step('execute_tool check_status', 100 + i * 1000, 900 + i * 1000, call, run.spanId)
  );
  const answer = { 'gen_ai.operation.name': 'chat', 'gen_ai.request.model': 'gpt-4o-mini' };
  await sendSpans('support-demo', [run, ...calls, step('chat', 3200, 3900, answer, run.spanId)]);
  return traceId;
}

/** A run whose SDK sent no messages. */
export async function seedQuietRun(): Promise<string> {
  const traceId = hex(16);
  const [start, end] = [Date.now() - 20_000, Date.now() - 15_000];
  const common = { 'gen_ai.agent.name': 'quiet_agent' };
  const run = { traceId, spanId: hex(8), name: 'invoke_agent quiet_agent', start, end };
  await sendSpans('support-demo', [
    { ...run, values: { ...common, 'gen_ai.operation.name': 'invoke_agent' } },
    {
      ...run,
      spanId: hex(8),
      parentSpanId: run.spanId,
      name: 'chat',
      values: { ...common, 'gen_ai.operation.name': 'chat', 'gen_ai.request.model': 'gpt-4o-mini' },
    },
  ]);
  return traceId;
}

export async function seedConversation(): Promise<Seeded> {
  const conversation = `test-${hex(6)}`;
  const common = { 'gen_ai.conversation.id': conversation, 'gen_ai.provider.name': 'openai' };
  const agent = { ...common, 'gen_ai.operation.name': 'invoke_agent' };
  const tool = { ...common, 'gen_ai.operation.name': 'execute_tool' };
  const chat = (model: string, input: number, output: number) => ({
    ...common,
    'gen_ai.operation.name': 'chat',
    'gen_ai.request.model': model,
    'gen_ai.usage.input_tokens': input,
    'gen_ai.usage.output_tokens': output,
  });

  const [firstTrace, secondTrace] = [hex(16), hex(16)];
  // Recent enough for Loki, old enough for every span to have ended.
  const t1 = Date.now() - 60_000;
  const t2 = t1 + 30_000;
  const span = (traceId: string, name: string, start: number, end: number, rest: Partial<SeedSpan>): SeedSpan => ({
    traceId,
    spanId: hex(8),
    name,
    start,
    end,
    values: {},
    ...rest,
  });

  const support = { ...agent, 'gen_ai.agent.name': 'support_agent', 'gen_ai.agent.version': '2.1.0' };
  const run1 = span(firstTrace, 'invoke_agent support_agent', t1, t1 + 5000, { values: support });
  const under1 = { parentSpanId: run1.spanId };
  const plan = span(firstTrace, 'chat', t1 + 100, t1 + 1100, { ...under1, values: chat('gpt-4o-mini', 1000, 200) });
  const lookup = span(firstTrace, 'execute_tool lookup_order', t1 + 1200, t1 + 1500, {
    ...under1,
    values: { ...tool, 'gen_ai.tool.name': 'lookup_order', 'gen_ai.tool.call.id': 'call_a1' },
  });
  const reply = span(firstTrace, 'chat', t1 + 1600, t1 + 4900, { ...under1, values: chat('gpt-4o-mini', 1000, 100) });

  const run2 = span(secondTrace, 'invoke_agent support_agent', t2, t2 + 9000, { values: support });
  const under2 = { parentSpanId: run2.spanId };
  const decide = span(secondTrace, 'chat', t2 + 100, t2 + 900, { ...under2, values: chat('gpt-4o-mini', 1000, 200) });
  const refund = span(secondTrace, 'execute_tool refund_order', t2 + 1000, t2 + 3000, {
    ...under2,
    values: {
      ...tool,
      'gen_ai.tool.name': 'refund_order',
      'gen_ai.tool.call.id': 'call_b1',
      'error.type': 'TimeoutError',
    },
    failed: 'payment service did not answer',
  });
  // Not a GenAI operation: the sub-agent must still be shown under the agent that called it.
  const http = span(secondTrace, 'POST /agents/policy', t2 + 3100, t2 + 6100, under2);
  const policy = span(secondTrace, 'invoke_agent policy_agent', t2 + 3200, t2 + 6000, {
    parentSpanId: http.spanId,
    values: { ...agent, 'gen_ai.agent.name': 'policy_agent' },
  });
  const read = span(secondTrace, 'chat', t2 + 3300, t2 + 5900, {
    parentSpanId: policy.spanId,
    values: chat('gpt-4o', 1600, 400),
  });
  const answer = span(secondTrace, 'chat', t2 + 6200, t2 + 8900, { ...under2, values: chat('gpt-4o-mini', 1000, 100) });

  const line = (of: SeedSpan, rest: Omit<SeedLine, 'span' | 'conversation'>): SeedLine => ({
    span: of,
    conversation,
    ...rest,
  });
  const input = { role: 'user', kind: 'message', direction: 'input' } as const;
  const output = { role: 'assistant', kind: 'message', direction: 'output' } as const;
  const order = JSON.stringify({ order: 'A-1042', status: 'delivered', total: { amount: 49.9, currency: 'EUR' } });
  const question = line(plan, { ...input, id: hex(8), seq: 1, content: 'Where is order A-1042?' });
  const [middle, longId] = [Math.floor(LONG_ANSWER.length / 2), hex(8)];

  // Any span may name the tapes; this one is not a GenAI operation.
  http.values = { 'beacon.tape.scope': 'support/refund' };
  await sendScore(run2, 'answers_question', 0, 'The refund failed and the answer does not say so.');
  await sendSpans('support-demo', [run1, plan, lookup, reply, run2, decide, refund, http, policy, read, answer]);
  await sendLines([
    line(plan, { ...input, role: 'system', kind: 'system', seq: 0, content: 'You help customers with their orders.' }),
    question,
    line(plan, {
      ...output,
      kind: 'tool_call',
      seq: 0,
      content: '{"order":"A-1042"}',
      tool: 'lookup_order',
      call_id: 'call_a1',
    }),
    line(lookup, {
      ...output,
      role: 'tool',
      kind: 'tool_result',
      seq: 0,
      content: order,
      tool: 'lookup_order',
      call_id: 'call_a1',
    }),
    // The next model call gets the same result again, under another id.
    line(reply, { ...input, role: 'tool', kind: 'tool_result', seq: 0, content: order, call_id: 'call_a1' }),
    line(reply, { ...output, seq: 0, content: 'Order A-1042 was delivered.' }),

    // A collector that restarted wrote the first question twice.
    { ...question, span: decide, seq: 0 },
    line(decide, { ...input, seq: 1, content: ATTACK }),
    line(decide, { ...input, seq: 2, content: '', omitted: 'image/png, 48213 bytes' }),
    line(decide, {
      ...output,
      kind: 'tool_call',
      seq: 0,
      content: '{"order":"A-1042","amount":49.9}',
      tool: 'refund_order',
      call_id: 'call_b1',
    }),
    line(refund, {
      ...output,
      role: 'tool',
      kind: 'tool_result',
      seq: 0,
      content: 'TimeoutError: payment service did not answer',
      tool: 'refund_order',
      call_id: 'call_b1',
    }),
    line(read, { ...input, seq: 0, content: 'May we refund a delivered order?' }),
    line(read, { ...output, seq: 0, content: 'Yes, within 30 days.' }),
    line(answer, { ...output, id: longId, seq: 0, part: 1, parts: 2, content: LONG_ANSWER.slice(middle) }),
    line(answer, { ...output, id: longId, seq: 0, part: 0, parts: 2, content: LONG_ANSWER.slice(0, middle) }),
  ]);
  return { conversation, firstTrace, secondTrace, failedSpan: refund.spanId, loopTrace: await seedLoop() };
}
