/** A GenAI operation, read from a Tempo search or from a whole trace. Times are in milliseconds. */
export interface Span {
  traceId: string;
  id: string;
  /** Nearest GenAI operation above this one. Spans in between that are not GenAI operations are skipped. */
  parent?: string;
  operation: string;
  start: number;
  duration: number;
  service: string;
  agent?: string;
  version?: string;
  conversation?: string;
  model?: string;
  source?: string;
  tool?: string;
  callId?: string;
  inputTokens: number;
  outputTokens: number;
  cachedTokens: number;
  cost?: number;
  /** `error.type`, present on every failed operation. */
  error?: string;
  errorMessage?: string;
}

interface OtlpValue {
  stringValue?: string;
  intValue?: string | number;
  doubleValue?: number;
  boolValue?: boolean;
}

interface OtlpAttribute {
  key: string;
  value: OtlpValue;
}

export interface SearchSpan {
  spanID: string;
  startTimeUnixNano: string;
  durationNanos: string;
  attributes?: OtlpAttribute[];
}

export interface SearchTrace {
  traceID: string;
  rootServiceName?: string;
  spanSets?: Array<{ spans: SearchSpan[]; matched: number }>;
}

export interface TraceResponse {
  trace?: {
    resourceSpans?: Array<{
      resource?: { attributes?: OtlpAttribute[] };
      scopeSpans?: Array<{
        spans?: Array<{
          traceId: string;
          spanId: string;
          parentSpanId?: string;
          startTimeUnixNano: string;
          endTimeUnixNano: string;
          attributes?: OtlpAttribute[];
          status?: { code?: string | number; message?: string };
        }>;
      }>;
    }>;
  };
}

/** What a search must return so that totals can be computed from its result. */
export const SEARCH_FIELDS = [
  'span.gen_ai.operation.name',
  'span.gen_ai.conversation.id',
  'span.gen_ai.agent.name',
  'span.gen_ai.agent.version',
  'span.beacon.agent.version_hash',
  'span.gen_ai.request.model',
  'span.gen_ai.usage.input_tokens',
  'span.gen_ai.usage.output_tokens',
  'span.gen_ai.usage.cache_read.input_tokens',
  'span.gen_ai.tool.name',
  'span.gen_ai.tool.call.id',
  'span.beacon.cost.usd',
  'span.beacon.source',
  'span.error.type',
  'span:statusMessage',
  'status',
  'span:parentID',
  'nestedSetLeft',
  'nestedSetRight',
].join(', ');

type Attributes = Map<string, string | number>;

function readAttributes(list: OtlpAttribute[] = []): Attributes {
  const out: Attributes = new Map();
  for (const { key, value } of list) {
    if (value.stringValue !== undefined) {
      out.set(key, value.stringValue);
    } else if (value.intValue !== undefined) {
      out.set(key, Number(value.intValue));
    } else if (value.doubleValue !== undefined) {
      out.set(key, value.doubleValue);
    }
  }
  return out;
}

const ms = (nanos: string) => Number(nanos) / 1e6;

function toSpan(a: Attributes, base: Pick<Span, 'traceId' | 'id' | 'start' | 'duration' | 'service'>): Span {
  const text = (key: string) => (a.has(key) ? String(a.get(key)) || undefined : undefined);
  const count = (key: string) => Number(a.get(key) ?? 0);
  return {
    ...base,
    operation: text('gen_ai.operation.name') ?? '',
    agent: text('gen_ai.agent.name'),
    version: text('gen_ai.agent.version') ?? text('beacon.agent.version_hash'),
    conversation: text('gen_ai.conversation.id'),
    model: text('gen_ai.request.model'),
    source: text('beacon.source'),
    tool: text('gen_ai.tool.name'),
    callId: text('gen_ai.tool.call.id'),
    inputTokens: count('gen_ai.usage.input_tokens'),
    outputTokens: count('gen_ai.usage.output_tokens'),
    cachedTokens: count('gen_ai.usage.cache_read.input_tokens'),
    cost: a.has('beacon.cost.usd') ? count('beacon.cost.usd') : undefined,
    error: text('error.type') ?? (text('status') === 'error' ? '_OTHER' : undefined),
    errorMessage: text('statusMessage'),
  };
}

/** Tempo drops leading zeros from ids in search results. Loki and the trace API hold the full id. */
export const fullTraceId = (id: string) => id.padStart(32, '0');
const fullSpanId = (id: string) => id.padStart(16, '0');

/** Spans of one trace in a search result, with parents found through Tempo's nested set numbers. */
export function spansFromSearch(trace: SearchTrace): Span[] {
  const traceId = fullTraceId(trace.traceID);
  const seen = new Map<string, { span: Span; left: number; right: number; parentId: string }>();
  for (const raw of (trace.spanSets ?? []).flatMap((set) => set.spans)) {
    const a = readAttributes(raw.attributes);
    const id = fullSpanId(raw.spanID);
    const span = toSpan(a, {
      traceId,
      id,
      start: ms(raw.startTimeUnixNano),
      duration: ms(raw.durationNanos),
      service: trace.rootServiceName ?? '',
    });
    if (span.operation) {
      seen.set(id, {
        span,
        left: Number(a.get('nestedSetLeft') ?? 0),
        right: Number(a.get('nestedSetRight') ?? 0),
        parentId: fullSpanId(String(a.get('span:parentID') ?? '')),
      });
    }
  }
  const open: Array<{ id: string; right: number }> = [];
  const nodes = [...seen.values()].sort((x, y) => x.left - y.left);
  for (const { span, left, right, parentId } of nodes) {
    if (left <= 0) {
      // Tempo numbers only traces with a single root, so fall back to the direct parent.
      span.parent = seen.has(parentId) ? parentId : undefined;
      continue;
    }
    while (open.length > 0 && open[open.length - 1].right < left) {
      open.pop();
    }
    span.parent = open[open.length - 1]?.id;
    open.push({ id: span.id, right });
  }
  return nodes.map((n) => n.span).sort(byStart);
}

const hexId = (base64: string) =>
  Array.from(atob(base64), (c) => c.charCodeAt(0).toString(16).padStart(2, '0')).join('');

export interface Trace {
  spans: Span[];
  /** For every span of the trace, the GenAI operation it belongs to: itself or the nearest one above. */
  owner: Map<string, string>;
  /** Which tapes of llm-replay-proxy hold the run. Any span may say it, also one that is no GenAI operation. */
  tapeScope?: string;
}

/** The GenAI operations of a whole trace. */
export function spansFromTrace(response: TraceResponse): Trace {
  const parents = new Map<string, string>();
  const spans = new Map<string, Span>();
  let tapeScope: string | undefined;
  for (const { resource, scopeSpans } of response.trace?.resourceSpans ?? []) {
    const service = String(readAttributes(resource?.attributes).get('service.name') ?? '');
    for (const raw of (scopeSpans ?? []).flatMap((s) => s.spans ?? [])) {
      const id = hexId(raw.spanId);
      parents.set(id, raw.parentSpanId ? hexId(raw.parentSpanId) : '');
      const a = readAttributes(raw.attributes);
      tapeScope ??= a.get('beacon.tape.scope')?.toString();
      const span = toSpan(a, {
        traceId: hexId(raw.traceId),
        id,
        start: ms(raw.startTimeUnixNano),
        duration: ms(raw.endTimeUnixNano) - ms(raw.startTimeUnixNano),
        service,
      });
      if (raw.status?.code === 'STATUS_CODE_ERROR' || raw.status?.code === 2) {
        span.error ??= '_OTHER';
        span.errorMessage = raw.status.message || undefined;
      }
      if (span.operation) {
        spans.set(id, span);
      }
    }
  }
  const owner = new Map<string, string>();
  const ownerOf = (id: string | undefined): string | undefined => {
    const visited = new Set<string>();
    for (let at = id; at && !visited.has(at); at = parents.get(at)) {
      if (spans.has(at)) {
        return at;
      }
      visited.add(at);
    }
    return undefined;
  };
  for (const [id, parent] of parents) {
    const own = ownerOf(id);
    if (own) {
      owner.set(id, own);
    }
    const span = spans.get(id);
    if (span) {
      span.parent = ownerOf(parent);
    }
  }
  return { spans: [...spans.values()].sort(byStart), owner, tapeScope };
}

export const byStart = (a: { start: number }, b: { start: number }) => a.start - b.start;

export const isAgentRun = (span: Span) => span.operation === 'invoke_agent';
export const isToolCall = (span: Span) => span.operation === 'execute_tool';

/** Failed operations, without the ones that only failed because something inside them did. */
export function failures(spans: Span[]): Span[] {
  const failed = new Map(spans.filter((s) => s.error).map((s) => [`${s.traceId}/${s.id}`, s]));
  const byId = new Map(spans.map((s) => [`${s.traceId}/${s.id}`, s]));
  const causes = new Map(failed);
  for (const span of failed.values()) {
    for (let up = byId.get(`${span.traceId}/${span.parent}`); up; up = byId.get(`${up.traceId}/${up.parent}`)) {
      causes.delete(`${up.traceId}/${up.id}`);
    }
  }
  return [...causes.values()];
}
