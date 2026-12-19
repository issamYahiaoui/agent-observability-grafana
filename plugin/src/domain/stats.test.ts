import { searchSpans } from '../../fixtures';
import { agentStats, atLeast, quantile, toolStats, toolStatsFromMetrics } from './stats';

describe('stats', () => {
  it('gives a sub-agent its own cost and leaves it out of its caller', () => {
    const rows = agentStats(searchSpans);
    const support = rows.find((r) => r.agent === 'support_agent');
    const policy = rows.find((r) => r.agent === 'policy_agent');
    expect(support).toMatchObject({ version: '2.1.0', count: 2, errors: 0 });
    expect(support?.cost.usd).toBeCloseTo(0.00096, 10);
    expect(policy).toMatchObject({ version: 'unknown', count: 1 });
    expect(policy?.cost.usd).toBeCloseTo(0.008, 10);
  });

  it('gives two versions of an agent separate rows and error rates', () => {
    const runs = searchSpans.filter((s) => s.agent === 'support_agent');
    const next = runs.map((s) => ({ ...s, version: '2.2.0', error: 'TimeoutError' }));
    const rows = agentStats([...runs, ...next]).map(({ version, count, errors }) => ({ version, count, errors }));
    expect(rows).toEqual([
      { version: '2.1.0', count: 2, errors: 0 },
      { version: '2.2.0', count: 2, errors: 2 },
    ]);
  });

  it('counts calls and failures per tool', () => {
    const rows = toolStats(searchSpans);
    expect(rows.find((r) => r.tool === 'refund_order')).toMatchObject({ count: 1, errors: 1, p50: 2000, p95: 2000 });
    expect(rows.find((r) => r.tool === 'lookup_order')).toMatchObject({ count: 1, errors: 0 });
  });

  it('keeps a rare tool that metrics do not count yet', () => {
    const row = (tool: string, count: number) => ({ tool, count, errors: 0, p50: 1, p95: 1 });
    expect(atLeast([row('search', 900)], [row('search', 30), row('refund', 1)])).toEqual([
      row('search', 900),
      row('refund', 1),
    ]);
  });

  it('interpolates quantiles', () => {
    expect(quantile([10, 20, 30, 40], 0.5)).toBe(25);
    expect(quantile([10], 0.95)).toBe(10);
  });

  it('reads tool statistics from metrics, where a tool without failures is absent from the errors', () => {
    const series = (tool: string, value: string) => ({
      metric: { gen_ai_tool_name: tool },
      value: [1797696000, value] as [number, string],
    });
    const result = toolStatsFromMetrics({
      count: [series('search', '12.02'), series('refund', '40.1'), series('idle', '0')],
      errors: [series('refund', '3.9')],
      p50: [series('search', '50'), series('refund', '75')],
      p95: [series('search', '95'), series('refund', '250')],
    });
    expect(result).toEqual([
      { tool: 'refund', count: 40, errors: 4, p50: 75, p95: 250 },
      { tool: 'search', count: 12, errors: 0, p50: 50, p95: 95 },
    ]);
  });
});
