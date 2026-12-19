import { searchSpans, searchTraces, traceResponses } from '../../fixtures';
import { failures, spansFromSearch, spansFromTrace, type SearchTrace, type Span } from './spans';

const ids = (spans: Span[]) => spans.map((s) => s.id);

describe('spans', () => {
  it('reads the same operations, totals and parents from a search and from the whole trace', () => {
    for (const response of traceResponses) {
      const { spans } = spansFromTrace(response);
      const searched = searchSpans.filter((s) => s.traceId === spans[0].traceId);
      const pick = (list: Span[]) =>
        list
          .map(({ id, parent, operation, agent, tool, model, inputTokens, outputTokens, cost, error }) => ({
            id,
            parent,
            operation,
            agent,
            tool,
            model,
            inputTokens,
            outputTokens,
            cost,
            error,
          }))
          .sort((a, b) => a.id.localeCompare(b.id));
      expect(pick(searched)).toEqual(pick(spans));
    }
  });

  it('puts a sub-agent under the agent that called it, across a span that is not a GenAI operation', () => {
    const { spans, owner } = spansFromTrace(traceResponses[1]);
    const support = spans.find((s) => s.agent === 'support_agent');
    const policy = spans.find((s) => s.agent === 'policy_agent');
    expect(policy?.parent).toBe(support?.id);
    const other = [...owner.keys()].filter((id) => !ids(spans).includes(id));
    expect(other.map((id) => owner.get(id))).toEqual([support?.id]);
  });

  it('restores the leading zeros that Tempo drops from ids', () => {
    const [span] = spansFromSearch({ ...searchTraces[0], traceID: 'abc' });
    expect(span.traceId).toBe('abc'.padStart(32, '0'));
  });

  it('falls back to the direct parent when Tempo has no nested set numbers', () => {
    const flat = searchTraces.find((t) => t.rootServiceName === 'support-demo' && t.spanSets?.[0].matched === 4);
    const trace = JSON.parse(JSON.stringify(flat)) as SearchTrace;
    for (const span of trace.spanSets?.[0].spans ?? []) {
      span.attributes = span.attributes?.filter((a) => !a.key.startsWith('nestedSet'));
    }
    const spans = spansFromSearch(trace);
    const root = spans.find((s) => s.operation === 'invoke_agent');
    expect(spans.filter((s) => s !== root).every((s) => s.parent === root?.id)).toBe(true);
  });

  it('counts a failure once when it also failed the operations around it', () => {
    const { spans } = spansFromTrace(traceResponses[1]);
    const failed = spans.map((s) => (s.agent === 'support_agent' ? { ...s, error: 'TimeoutError' } : s));
    expect(failures(failed).map((s) => s.tool)).toEqual(['refund_order']);
  });

  it('reads the tape scope from any span, also one that is not a GenAI operation', () => {
    const trace = JSON.parse(JSON.stringify(traceResponses[1])) as (typeof traceResponses)[1];
    expect(spansFromTrace(trace).tapeScope).toBeUndefined();
    const spans = trace.trace?.resourceSpans?.flatMap((r) => r.scopeSpans ?? []).flatMap((s) => s.spans ?? []) ?? [];
    const other = spans.find((s) => !s.attributes?.some((a) => a.key === 'gen_ai.operation.name'));
    other!.attributes = [{ key: 'beacon.tape.scope', value: { stringValue: 'checkout/refund' } }];
    expect(spansFromTrace(trace).tapeScope).toBe('checkout/refund');
  });

  it('has no spans for a trace Tempo does not have', () => {
    expect(spansFromTrace({ trace: {} }).spans).toEqual([]);
  });
});
