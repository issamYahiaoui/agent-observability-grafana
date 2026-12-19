import { sumCost, type Cost } from './conversations';
import { isAgentRun, isToolCall, type Span } from './spans';

export interface Stats {
  count: number;
  errors: number;
  p50: number;
  p95: number;
}

export interface AgentStats extends Stats {
  agent: string;
  version: string;
  cost: Cost;
}

export interface ToolStats extends Stats {
  tool: string;
}

/** Linear interpolation between the closest ranks. */
export function quantile(sorted: number[], q: number): number {
  const at = (sorted.length - 1) * q;
  const low = sorted[Math.floor(at)];
  return low + (sorted[Math.ceil(at)] - low) * (at % 1);
}

function stats(spans: Span[]): Stats {
  const durations = spans.map((s) => s.duration).sort((a, b) => a - b);
  return {
    count: spans.length,
    errors: spans.filter((s) => s.error).length,
    p50: quantile(durations, 0.5),
    p95: quantile(durations, 0.95),
  };
}

function groupBy(spans: Span[], key: (s: Span) => string): Span[][] {
  const groups = new Map<string, Span[]>();
  for (const span of spans) {
    const group = groups.get(key(span));
    if (group) {
      group.push(span);
    } else {
      groups.set(key(span), [span]);
    }
  }
  return [...groups.values()];
}

/** One row per agent and version. A sub-agent's model calls count for the sub-agent only. */
export function agentStats(spans: Span[]): AgentStats[] {
  const byId = new Map(spans.map((s) => [`${s.traceId}/${s.id}`, s]));
  const work = new Map<Span, Span[]>();
  for (const span of spans) {
    let up: Span | undefined = span;
    while (up && !isAgentRun(up)) {
      up = byId.get(`${up.traceId}/${up.parent}`);
    }
    if (up) {
      work.set(up, [...(work.get(up) ?? []), span]);
    }
  }
  return groupBy(spans.filter(isAgentRun), (s) => JSON.stringify([s.agent, s.version]))
    .map((runs) => ({
      ...stats(runs),
      agent: runs[0].agent ?? runs[0].service,
      version: runs[0].version ?? 'unknown',
      cost: sumCost(runs.flatMap((r) => work.get(r) ?? [])),
    }))
    .sort((a, b) => b.count - a.count);
}

export function toolStats(spans: Span[]): ToolStats[] {
  return groupBy(spans.filter(isToolCall), (s) => s.tool ?? 'unknown')
    .map((calls) => ({ ...stats(calls), tool: calls[0].tool ?? 'unknown' }))
    .sort((a, b) => b.count - a.count);
}

type PrometheusResult = Array<{ metric: Record<string, string>; value: [number, string] }>;

const CALLS = 'gen_ai_execute_tool_duration_seconds_count';
const BUCKETS = 'gen_ai_execute_tool_duration_seconds_bucket';

/** The overview dashboard's definitions, per tool, over the last `seconds`. */
export const toolQueries = (seconds: number) => {
  const range = `[${Math.ceil(seconds)}s]`;
  const latency = (q: number) =>
    `histogram_quantile(${q}, sum by (le, gen_ai_tool_name) (rate(${BUCKETS}${range}))) * 1000`;
  return {
    count: `sum by (gen_ai_tool_name) (increase(${CALLS}${range}))`,
    errors: `sum by (gen_ai_tool_name) (increase(${CALLS}{error_type!=""}${range}))`,
    p50: latency(0.5),
    p95: latency(0.95),
  };
};

export function toolStatsFromMetrics(results: Record<keyof Stats, PrometheusResult>): ToolStats[] {
  const value = (of: keyof Stats, tool: string) =>
    Number(results[of].find((r) => r.metric.gen_ai_tool_name === tool)?.value[1] ?? 0);
  return results.count
    .map(({ metric: { gen_ai_tool_name: tool = 'unknown' } }) => ({
      tool,
      count: Math.round(value('count', tool)),
      errors: Math.round(value('errors', tool)),
      p50: value('p50', tool),
      p95: value('p95', tool),
    }))
    .filter((t) => t.count > 0)
    .sort((a, b) => b.count - a.count);
}

/** Metrics miss the first call of a new tool. The calls that were read one by one are a lower bound. */
export function atLeast(metrics: ToolStats[], read: ToolStats[]): ToolStats[] {
  const counted = new Map(metrics.map((t) => [t.tool, t]));
  for (const tool of read) {
    if (tool.count > (counted.get(tool.tool)?.count ?? 0)) {
      counted.set(tool.tool, tool);
    }
  }
  return [...counted.values()].sort((a, b) => b.count - a.count);
}
