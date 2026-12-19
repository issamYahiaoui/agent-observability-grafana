import { getBackendSrv } from '@grafana/runtime';
import { lastValueFrom } from 'rxjs';

import { groupRuns, type Run } from './domain/conversations';
import { readFindings, type Finding } from './domain/findings';
import { readScores, type Score } from './domain/scores';
import { readMessages, type LokiResponse, type Message } from './domain/messages';
import {
  fullTraceId,
  isToolCall,
  SEARCH_FIELDS,
  spansFromSearch,
  spansFromTrace,
  type SearchTrace,
  type Span,
  type Trace,
  type TraceResponse,
} from './domain/spans';
import { atLeast, toolQueries, toolStats, toolStatsFromMetrics, type Stats, type ToolStats } from './domain/stats';
import type { Sources } from './settings';

/** Milliseconds since the epoch. */
export interface Range {
  from: number;
  to: number;
}

/** Newest traces read per search. Pages say so when there were more. */
export const MAX_TRACES = 500;
/** Newest runs shown on a conversation page. */
export const MAX_RUNS = 100;
/** Tempo's default `max_spans_per_span_set`: asking for more is refused. */
const SPANS_PER_TRACE = 100;
/** Whole traces fetched when a search result holds only part of a long run. */
const MAX_WHOLE_TRACES = 50;
const IDS_PER_QUERY = 40;
/** Loki's default `max_entries_limit_per_query`: asking for more is refused. */
const LINES_PER_QUERY = 5000;
const MAX_LINES = 50_000;

const ANY_OPERATION = '{ span.gen_ai.operation.name != nil }';
const FAILED = '(span.error.type != nil || status = error)';

async function get<T>(uid: string, path: string, params: Record<string, string | number> = {}): Promise<T> {
  const url = `/api/datasources/proxy/uid/${encodeURIComponent(uid)}/${path}`;
  const request = getBackendSrv().fetch<T>({ url, params, showErrorAlert: false });
  return (await lastValueFrom(request)).data;
}

/** The reason a request failed, as the data source or Grafana gave it. */
export function errorText(error: unknown): string {
  if (typeof error === 'object' && error !== null) {
    const { data, message, statusText } = error as {
      data?: string | { message?: string; error?: string };
      message?: string;
      statusText?: string;
    };
    const detail = typeof data === 'string' ? data : (data?.message ?? data?.error);
    return (detail || message || statusText || 'Unknown error').trim();
  }
  return String(error);
}

const chunks = <T>(list: T[], size: number): T[][] =>
  Array.from({ length: Math.ceil(list.length / size) }, (_, i) => list.slice(i * size, (i + 1) * size));

/** TraceQL strings use Go's escapes, which JSON's are a subset of. */
const quote = (text: string) => JSON.stringify(text);

async function search(uid: string, query: string, range: Range, limit: number, spss = SPANS_PER_TRACE) {
  const { traces } = await get<{ traces?: SearchTrace[] }>(uid, 'api/search', {
    q: `${query} with (most_recent=true)`,
    start: Math.floor(range.from / 1000),
    end: Math.ceil(range.to / 1000),
    limit,
    spss,
  });
  return traces ?? [];
}

export interface Filters {
  agent?: string;
  model?: string;
  source?: string;
  service?: string;
  errors?: boolean;
  /** A rule's name, or ANY_FINDING. */
  finding?: string;
}

export const ANY_FINDING = 'any';

export interface SearchResult {
  spans: Span[];
  /** Tempo had more traces than `MAX_TRACES`. */
  cut: boolean;
  /** Runs so long that only their first steps were read. */
  partialRuns: number;
}

/** Every GenAI operation of the traces that match all of `conditions`, not only the matching ones. */
async function searchSpans(uid: string, conditions: string[], range: Range): Promise<SearchResult> {
  const wholeTraces = [...conditions, ANY_OPERATION].join(' && ');
  const traces = await search(uid, `(${wholeTraces}) | select(${SEARCH_FIELDS})`, range, MAX_TRACES);
  const long = traces.filter((t) => t.spanSets?.some((set) => set.matched > set.spans.length));
  const refetch = new Set(long.slice(0, MAX_WHOLE_TRACES).map((t) => t.traceID));
  const spans = await Promise.all(
    traces.map(async (t) => (refetch.has(t.traceID) ? (await getTrace(uid, t.traceID)).spans : spansFromSearch(t)))
  );
  return { spans: spans.flat(), cut: traces.length >= MAX_TRACES, partialRuns: long.length - refetch.size };
}

export const searchAll = (sources: Sources, range: Range) => searchSpans(sources.tempo, [], range);

/**
 * Runs that match the filters, plus the other runs of the same conversations: otherwise a filter would
 * change a conversation's totals, not only whether it is listed.
 */
export async function searchRuns(sources: Sources, range: Range, filters: Filters): Promise<SearchResult> {
  const conditions = [
    filters.agent && `{ span.gen_ai.agent.name = ${quote(filters.agent)} }`,
    filters.model && `{ span.gen_ai.request.model = ${quote(filters.model)} }`,
    filters.source && `{ span.beacon.source = ${quote(filters.source)} }`,
    filters.service && `{ resource.service.name = ${quote(filters.service)} }`,
    filters.errors && `{ span.gen_ai.operation.name != nil && ${FAILED} }`,
  ].filter((c) => typeof c === 'string' && c !== '') as string[];
  const found = filters.finding
    ? await searchRunsWithFinding(sources, conditions, range, filters.finding)
    : await searchSpans(sources.tempo, conditions, range);
  if (conditions.length === 0 && !filters.finding) {
    return found;
  }
  const ids = [...new Set(found.spans.flatMap((s) => s.conversation ?? []))];
  const siblings = await Promise.all(
    chunks(ids, IDS_PER_QUERY).map((some) => searchSpans(sources.tempo, [inConversations(some)], range))
  );
  const known = new Set(found.spans.map((s) => s.traceId));
  return {
    spans: found.spans.concat(siblings.flatMap((r) => r.spans).filter((s) => !known.has(s.traceId))),
    cut: found.cut || siblings.some((r) => r.cut),
    partialRuns: found.partialRuns + siblings.reduce((sum, r) => sum + r.partialRuns, 0),
  };
}

/** Findings are in Loki and runs in Tempo, so the runs are looked up by their trace ids. */
async function searchRunsWithFinding(sources: Sources, conditions: string[], range: Range, rule: string) {
  const { found, cut } = await loadFindings(sources, range, rule === ANY_FINDING ? '' : `| rule=${quote(rule)}`);
  const ids = [...found.keys()].slice(0, MAX_TRACES);
  const pages = await Promise.all(
    chunks(ids, IDS_PER_QUERY).map((some) => {
      const these = `{ ${some.map((id) => `trace:id = ${quote(id)}`).join(' || ')} }`;
      return searchSpans(sources.tempo, [these, ...conditions], range);
    })
  );
  return {
    spans: pages.flatMap((p) => p.spans),
    cut: cut || found.size > ids.length,
    partialRuns: pages.reduce((sum, p) => sum + p.partialRuns, 0),
  };
}

/** Newest findings in the range by trace id. A finding carries the end time of the step it points to. */
export async function loadFindings(sources: Sources, range: Range, filter = '') {
  const page = await get<LokiResponse>(sources.loki, 'loki/api/v1/query_range', {
    query: `{service_name="beacon-findings"} ${filter}`.trim(),
    start: nanos(range.from),
    end: nanos(range.to + MINUTE),
    limit: LINES_PER_QUERY,
    direction: 'backward',
  });
  const lines = page.data.result.reduce((sum, s) => sum + s.values.length, 0);
  return { found: readFindings([page]), cut: lines >= LINES_PER_QUERY };
}

const MINUTE = 60_000;
const nanos = (ms: number) => `${Math.round(ms)}000000`;

const inConversations = (ids: string[]) =>
  `{ ${ids.map((id) => `span.gen_ai.conversation.id = ${quote(id)}`).join(' || ')} }`;

/** Values seen for a filter in the time range. */
export async function tagValues(sources: Sources, attribute: string, range: Range): Promise<string[]> {
  const { tagValues } = await get<{ tagValues?: Array<{ value: string }> }>(
    sources.tempo,
    `api/v2/search/tag/${attribute}/values`,
    { start: Math.floor(range.from / 1000), end: Math.ceil(range.to / 1000) }
  );
  return (tagValues ?? []).map((t) => t.value).sort();
}

const getTrace = async (uid: string, traceId: string): Promise<Trace> =>
  spansFromTrace(await get<TraceResponse>(uid, `api/v2/traces/${fullTraceId(traceId)}`));

export interface ConversationData {
  id?: string;
  runs: Run[];
  owner: Trace['owner'];
  /** By trace id, for runs whose model calls are on tape. */
  tapeScopes: Map<string, string>;
  messages: Message[];
  findings: Map<string, Finding[]>;
  scores: Map<string, Score[]>;
  /** Loki could not be read. The steps are still shown. */
  messagesError?: string;
  /** The conversation has more runs than `MAX_RUNS`. */
  cut: boolean;
  /** Loki has more lines than were read. */
  linesCut: boolean;
  unreadable: number;
}

const DAY = 24 * 3600 * 1000;

/** A conversation by its id, or the conversation a trace belongs to. */
export async function loadConversation(
  sources: Sources,
  target: { id?: string; trace?: string },
  range?: Range
): Promise<ConversationData> {
  let traces: Trace[] = [];
  let { id } = target;
  if (target.trace) {
    const trace = await getTrace(sources.tempo, target.trace);
    traces = [trace];
    id = trace.spans.find((s) => s.conversation)?.conversation;
    const start = trace.spans[0]?.start ?? 0;
    range ??= { from: start - DAY, to: start + DAY };
  }
  let cut = false;
  if (id && range) {
    const found = await search(sources.tempo, inConversations([id]), range, MAX_RUNS, 1);
    cut = found.length >= MAX_RUNS;
    const known = new Set(traces.flatMap((t) => t.spans.map((s) => s.traceId)));
    const others = found.filter((t) => !known.has(fullTraceId(t.traceID)));
    traces = traces.concat(await Promise.all(others.map((t) => getTrace(sources.tempo, t.traceID))));
  }
  const runs = groupRuns(traces.flatMap((t) => t.spans));
  const owner = new Map(traces.flatMap((t) => [...t.owner]));
  const tapeScopes = new Map(traces.flatMap((t) => (t.tapeScope ? [[t.spans[0]?.traceId, t.tapeScope]] : [])));
  const steps = { id, runs, owner, tapeScopes, cut };
  const empty = { messages: [], findings: new Map(), scores: new Map(), linesCut: false, unreadable: 0 };
  try {
    return { ...steps, ...(runs.length > 0 ? await loadMessages(sources.loki, runs) : empty) };
  } catch (error) {
    return { ...steps, ...empty, messagesError: errorText(error) };
  }
}

async function loadMessages(uid: string, runs: Run[]) {
  // A message carries its step's end time. The margin covers clocks that disagree a little.
  const start = nanos(Math.min(...runs.map((r) => r.start)) - MINUTE);
  const end = nanos(Math.max(...runs.map((r) => r.end)) + MINUTE);
  const ids = chunks(
    runs.map((r) => r.traceId),
    IDS_PER_QUERY
  );
  const read = (services: string, until = end) =>
    Promise.all(
      ids.map((some) => allLines(uid, `{service_name=~"${services}"} | trace_id=~"${some.join('|')}"`, start, until))
    );
  const [pages, findings, scores] = await Promise.all([
    read('beacon-content'),
    read('beacon-findings'),
    // A test that is replayed scores a run long after it ended.
    read('beacon-scores|beacon-replay|beacon-sample-evals', nanos(Math.max(...runs.map((r) => r.end)) + DAY)),
  ]);
  return {
    ...readMessages(pages.flatMap((p) => p.responses)),
    findings: readFindings(findings.flatMap((p) => p.responses)),
    scores: readScores(scores.flatMap((p) => p.responses)),
    linesCut: pages.some((p) => p.cut),
  };
}

/** Reads past Loki's limit per query by starting again from the last line. Repeated lines are dropped later. */
async function allLines(uid: string, query: string, start: string, end: string) {
  const responses: LokiResponse[] = [];
  let read = 0;
  for (;;) {
    const page = await get<LokiResponse>(uid, 'loki/api/v1/query_range', {
      query,
      start,
      end,
      limit: LINES_PER_QUERY,
      direction: 'forward',
    });
    responses.push(page);
    const times = page.data.result.flatMap((s) => s.values.map(([at]) => at));
    read += times.length;
    if (times.length < LINES_PER_QUERY) {
      return { responses, cut: false };
    }
    // Nanosecond timestamps all have 19 digits, so they sort as text.
    const last = times.sort()[times.length - 1];
    if (read >= MAX_LINES || last === start) {
      return { responses, cut: true };
    }
    start = last;
  }
}

export interface ToolsData {
  tools: ToolStats[];
  /** Counted from metrics because there were too many runs to read. */
  fromMetrics: boolean;
  spans: Span[];
  partialRuns: number;
}

/**
 * Tool calls are counted from spans: a counter that appears with its first call hides that call from
 * `increase()`, so metrics undercount rare tools. With more runs than a search returns, only metrics cover
 * the whole range.
 */
export async function loadTools(sources: Sources, range: Range): Promise<ToolsData> {
  const { spans, cut, partialRuns } = await searchAll(sources, range);
  if (!cut) {
    return { tools: toolStats(spans), fromMetrics: false, spans, partialRuns };
  }
  const queries = toolQueries((range.to - range.from) / 1000);
  type Result = Parameters<typeof toolStatsFromMetrics>[0][keyof Stats];
  const run = async (query: string) =>
    (
      await get<{ data: { result: Result } }>(sources.prometheus, 'api/v1/query', {
        query,
        time: range.to / 1000,
      })
    ).data.result;
  const [count, errors, p50, p95] = await Promise.all(
    [queries.count, queries.errors, queries.p50, queries.p95].map(run)
  );
  const tools = atLeast(toolStatsFromMetrics({ count, errors, p50, p95 }), toolStats(spans));
  return { tools, fromMetrics: true, spans, partialRuns: 0 };
}

/** The newest failed tool calls, whatever the number of runs in the range. */
export async function latestToolFailures(sources: Sources, range: Range, limit: number): Promise<Span[]> {
  const query = `{ span.gen_ai.operation.name = "execute_tool" && ${FAILED} } | select(${SEARCH_FIELDS})`;
  const traces = await search(sources.tempo, query, range, limit);
  return traces
    .flatMap(spansFromSearch)
    .filter(isToolCall)
    .sort((a, b) => b.start - a.start)
    .slice(0, limit);
}
