import { lokiResponse, traceResponses } from '../../fixtures';
import { groupRuns } from './conversations';
import { readMessages, type Message } from './messages';
import { spansFromTrace, type Span } from './spans';
import { buildTranscript, type Step } from './transcript';

const traces = traceResponses.slice(0, 2).map(spansFromTrace);
const runs = groupRuns(traces.flatMap((t) => t.spans));
const owner = new Map(traces.flatMap((t) => [...t.owner]));
const { messages } = readMessages([lokiResponse]);

const name = (s: Span) => s.tool ?? s.agent ?? s.model;
const outline = (steps: Step[]): unknown[] =>
  steps.map((s) => (s.children.length > 0 ? [name(s.span), outline(s.children)] : name(s.span)));
const flat = (steps: Step[]): Step[] => steps.flatMap((s) => [s, ...flat(s.children)]);
const texts = (list: Message[]) => list.map((m) => m.content);

describe('transcript', () => {
  const [first, second] = buildTranscript(runs, owner, messages);

  it('keeps steps in order, with the sub-agent inside its caller', () => {
    expect(outline(first.steps)).toEqual([['support_agent', ['gpt-4o-mini', 'lookup_order', 'gpt-4o-mini']]]);
    expect(outline(second.steps)).toEqual([
      ['support_agent', ['gpt-4o-mini', 'refund_order', ['policy_agent', ['gpt-4o']], 'gpt-4o-mini']],
    ]);
  });

  it('shows a tool result once, on the step that ran the tool, with its arguments', () => {
    const [, plan, lookup, reply] = flat(first.steps);
    expect(plan.asked).toEqual(['lookup_order']);
    expect(plan.output).toEqual([]);
    expect(texts(lookup.input)).toEqual(['{"order":"A-1042"}']);
    expect(lookup.output).toHaveLength(1);
    expect(reply.input).toEqual([]);
    expect(texts(reply.output)).toEqual(['Order A-1042 was delivered.']);
  });

  it('keeps what a tool step recorded itself, even when calls share an id', () => {
    const tool = runs[0].spans.find((s) => s.tool);
    const call = messages.find((m) => m.kind === 'tool_call' && m.callId === tool?.callId);
    if (!tool || !call) {
      throw new Error('the fixture has no tool call');
    }
    const twin = { ...tool, id: 'twin' };
    const own = [tool.id, twin.id].map((spanId) => ({ ...call, id: `own-${spanId}`, spanId }));
    const [run] = buildTranscript(
      [{ ...runs[0], spans: [...runs[0].spans, twin] }],
      new Map([...owner, [twin.id, twin.id]]),
      own
    );
    expect(flat(run.steps).flatMap((s) => s.input.map((m) => m.id))).toEqual(own.map((m) => m.id));
  });

  it('drops a message that was written twice', () => {
    const all = [first, second].flatMap((t) => flat(t.steps)).flatMap((s) => [...s.input, ...s.output]);
    expect(texts(all).filter((t) => t === 'Where is order A-1042?')).toHaveLength(1);
    expect(new Set(all.map((m) => m.id)).size).toBe(all.length);
  });

  it('keeps a tool call in the model call when no step ran it', () => {
    const withoutTool = runs.map((r) => ({ ...r, spans: r.spans.filter((s) => !s.tool) }));
    const ownerWithoutTool = new Map(
      [...owner].filter(([, id]) => !runs.some((r) => r.spans.find((s) => s.id === id)?.tool))
    );
    const [run] = buildTranscript(withoutTool, ownerWithoutTool, messages);
    const [, plan] = flat(run.steps);
    expect(plan.output.map((m) => m.kind)).toEqual(['tool_call']);
  });

  it('still shows messages whose step is gone from Tempo', () => {
    const [run] = buildTranscript(runs, new Map(), messages);
    expect(texts(run.loose)).toContain('Order A-1042 was delivered.');
  });

  it('builds the steps of every recorded SDK without messages', () => {
    for (const response of traceResponses) {
      const trace = spansFromTrace(response);
      const [run] = buildTranscript(groupRuns(trace.spans), trace.owner, []);
      expect(flat(run.steps)).toHaveLength(trace.spans.length);
    }
  });
});
