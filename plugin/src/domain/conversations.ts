import { byStart, failures, isAgentRun, type Span } from './spans';

export interface Cost {
  /** Undefined when no model call in the group has a known price. */
  usd?: number;
  /** Some model calls have no known price, so the real cost is higher. */
  partial: boolean;
}

export interface Totals {
  start: number;
  end: number;
  agents: string[];
  inputTokens: number;
  outputTokens: number;
  cost: Cost;
  errors: number;
}

/** One trace: everything the agent did for one request. */
export interface Run extends Totals {
  traceId: string;
  conversation?: string;
  duration: number;
  spans: Span[];
}

export interface Conversation extends Totals {
  key: string;
  /** Undefined for a run that reported no conversation id: it is listed on its own. */
  id?: string;
  /** Time spent in runs, without the pauses between them. */
  duration: number;
  runs: Run[];
}

export function sumCost(spans: Span[]): Cost {
  const priced = spans.filter((s) => s.cost !== undefined);
  return {
    usd: priced.length > 0 ? priced.reduce((sum, s) => sum + (s.cost ?? 0), 0) : undefined,
    partial: priced.length > 0 && spans.some((s) => s.cost === undefined && s.inputTokens + s.outputTokens > 0),
  };
}

function totals(spans: Span[]): Totals {
  const named = spans.filter(isAgentRun).concat(spans);
  const agents = [...new Set(named.flatMap((s) => s.agent ?? []))];
  return {
    start: Math.min(...spans.map((s) => s.start)),
    end: Math.max(...spans.map((s) => s.start + s.duration)),
    agents: agents.length > 0 ? agents : [spans[0].service],
    inputTokens: spans.reduce((sum, s) => sum + s.inputTokens, 0),
    outputTokens: spans.reduce((sum, s) => sum + s.outputTokens, 0),
    cost: sumCost(spans),
    errors: failures(spans).length,
  };
}

export function groupRuns(spans: Span[]): Run[] {
  const traces = new Map<string, Span[]>();
  for (const span of [...spans].sort(byStart)) {
    traces.set(span.traceId, [...(traces.get(span.traceId) ?? []), span]);
  }
  return [...traces].map(([traceId, own]) => {
    const t = totals(own);
    // shortcut: a trace belongs to the first conversation it names, split it when one trace serves several
    return {
      ...t,
      traceId,
      spans: own,
      duration: t.end - t.start,
      conversation: own.find((s) => s.conversation)?.conversation,
    };
  });
}

/** Runs grouped by conversation id, newest conversation first. */
export function groupConversations(runs: Run[]): Conversation[] {
  const groups = new Map<string, Run[]>();
  for (const run of [...runs].sort(byStart)) {
    const key = run.conversation ? `id:${run.conversation}` : `trace:${run.traceId}`;
    groups.set(key, [...(groups.get(key) ?? []), run]);
  }
  return [...groups]
    .map(([key, own]) => ({
      ...totals(own.flatMap((r) => r.spans)),
      key,
      id: own[0].conversation,
      duration: own.reduce((sum, r) => sum + r.duration, 0),
      runs: own,
    }))
    .sort((a, b) => b.start - a.start);
}
