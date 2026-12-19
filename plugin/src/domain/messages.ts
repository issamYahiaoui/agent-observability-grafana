export type Kind = 'system' | 'message' | 'reasoning' | 'tool_call' | 'tool_result';

/** One message as the model or the tool saw it, joined from its parts. */
export interface Message {
  traceId: string;
  spanId: string;
  id: string;
  kind: Kind;
  role: string;
  direction: 'input' | 'output';
  seq: number;
  content: string;
  tool: string;
  callId: string;
  /** Why the content could not be recorded, for images and audio. */
  omitted: string;
  /** Parts of a long message that were not found in Loki. */
  missingParts: number;
}

export interface LokiResponse {
  data: { result: Array<{ stream: Record<string, string>; values: Array<[string, string]> }> };
}

interface Body {
  v: number;
  id: string;
  kind: Kind;
  role: string;
  direction: 'input' | 'output';
  seq: number;
  content: string;
  tool: string;
  call_id: string;
  omitted: string;
}

const KINDS: string[] = ['system', 'message', 'reasoning', 'tool_call', 'tool_result'];

function parseBody(line: string): Body | undefined {
  try {
    const body: Partial<Body> | null = JSON.parse(line);
    if (body?.v !== 1 || !body.id || !KINDS.includes(body.kind ?? '')) {
      return undefined;
    }
    return {
      v: 1,
      id: body.id,
      kind: body.kind ?? 'message',
      role: body.role ?? '',
      direction: body.direction === 'output' ? 'output' : 'input',
      seq: body.seq ?? 0,
      content: body.content ?? '',
      tool: body.tool ?? '',
      call_id: body.call_id ?? '',
      omitted: body.omitted ?? '',
    };
  } catch {
    return undefined;
  }
}

/** Messages from Loki lines. Parts of a split message are joined; a part that was written twice counts once. */
export function readMessages(responses: LokiResponse[]): { messages: Message[]; unreadable: number } {
  const whole = new Map<string, { body: Body; labels: Record<string, string>; parts: Map<number, string> }>();
  let unreadable = 0;
  for (const { stream, values } of responses.flatMap((r) => r.data.result)) {
    for (const [, line] of values) {
      const body = parseBody(line);
      if (!body) {
        unreadable++;
        continue;
      }
      const key = `${stream.trace_id}/${stream.span_id}/${body.id}`;
      const entry = whole.get(key) ?? { body, labels: stream, parts: new Map<number, string>() };
      entry.parts.set(Number(stream.part ?? 0), body.content);
      whole.set(key, entry);
    }
  }
  const messages = [...whole.values()].map(({ body, labels, parts }) => ({
    traceId: labels.trace_id ?? '',
    spanId: labels.span_id ?? '',
    id: body.id,
    kind: body.kind,
    role: body.role,
    direction: body.direction,
    seq: body.seq,
    content: [...parts]
      .sort(([a], [b]) => a - b)
      .map(([, text]) => text)
      .join(''),
    tool: body.tool,
    callId: body.call_id,
    omitted: body.omitted,
    missingParts: Math.max(0, Number(labels.parts ?? 1) - parts.size),
  }));
  return { messages, unreadable };
}

/** JSON objects and arrays indented for reading. Anything else comes back as it is. */
export function prettyJson(text: string): string {
  // JSON.parse would round integers this long, and an altered id is worse than a dense line.
  if (!/^\s*[[{]/.test(text) || /\d{16,}/.test(text)) {
    return text;
  }
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}
