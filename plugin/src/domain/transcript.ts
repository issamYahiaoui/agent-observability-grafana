import type { Run } from './conversations';
import type { Message } from './messages';
import { isToolCall, type Span, type Trace } from './spans';

export interface Step {
  span: Span;
  /** What went in, in order. For a tool call, its arguments. */
  input: Message[];
  /** What came out. For a tool call, its result. */
  output: Message[];
  /** Tools this model call asked for that have their own step. */
  asked: string[];
  children: Step[];
}

export interface RunTranscript {
  run: Run;
  steps: Step[];
  /** Messages whose step is no longer in Tempo. */
  loose: Message[];
}

const inOrder = (a: Message, b: Message) => a.seq - b.seq;

/** The steps of each run as a tree, with every message shown once, where it first happened. */
export function buildTranscript(runs: Run[], owner: Trace['owner'], messages: Message[]): RunTranscript[] {
  const shown = new Set<string>();

  return runs.map((run) => {
    const bySpan = new Map<string, Message[]>();
    const loose: Message[] = [];
    for (const message of messages.filter((m) => m.traceId === run.traceId)) {
      const at = owner.get(message.spanId);
      if (at) {
        bySpan.set(at, [...(bySpan.get(at) ?? []), message]);
      } else {
        loose.push(message);
      }
    }

    // A tool call reaches us up to three times: asked for by one model call, run by the tool, and sent
    // back to the next model call. It is shown once, on the step that ran the tool.
    const toolSteps = new Map<string, Span>();
    for (const span of run.spans.filter(isToolCall)) {
      for (const callId of [span.callId, ...(bySpan.get(span.id) ?? []).map((m) => m.callId)]) {
        if (callId) {
          toolSteps.set(callId, span);
        }
      }
    }
    const toolStepIds = new Set(run.spans.filter(isToolCall).map((s) => s.id));
    const moved = new Map<string, Message[]>();
    const asked = new Map<string, string[]>();
    for (const [spanId, own] of bySpan) {
      const kept = own.filter((m) => {
        const step = m.kind === 'tool_call' || m.kind === 'tool_result' ? toolSteps.get(m.callId) : undefined;
        if (!step || toolStepIds.has(spanId)) {
          return true;
        }
        moved.set(step.id, [...(moved.get(step.id) ?? []), m]);
        if (m.kind === 'tool_call' && m.direction === 'output') {
          asked.set(spanId, [...(asked.get(spanId) ?? []), m.tool || step.tool || 'a tool']);
        }
        return false;
      });
      bySpan.set(spanId, kept);
    }

    const once = (list: Message[]) => list.sort(inOrder).filter((m) => !shown.has(m.id) && Boolean(shown.add(m.id)));

    const toolStep = (span: Span, kind: Message['kind']) => {
      const own = (bySpan.get(span.id) ?? []).filter((m) => m.kind === kind);
      const elsewhere = (moved.get(span.id) ?? []).filter((m) => m.kind === kind).slice(0, 1);
      elsewhere.forEach((m) => shown.add(m.id));
      own.forEach((m) => shown.add(m.id));
      return own.length > 0 ? own.slice(0, 1) : elsewhere;
    };

    const build = (span: Span): Step => {
      if (isToolCall(span)) {
        return {
          span,
          input: toolStep(span, 'tool_call'),
          output: toolStep(span, 'tool_result'),
          asked: [],
          children: childrenOf(span.id),
        };
      }
      const own = bySpan.get(span.id) ?? [];
      // Evaluated in reading order, so that a repeated message stays where it is read first.
      const input = once(own.filter((m) => m.direction === 'input'));
      const children = childrenOf(span.id);
      const output = once(own.filter((m) => m.direction === 'output'));
      return { span, input, output, asked: asked.get(span.id) ?? [], children };
    };
    const childrenOf = (parent: string | undefined): Step[] => run.spans.filter((s) => s.parent === parent).map(build);

    const steps = childrenOf(undefined);
    return { run, steps, loose: once(loose) };
  });
}
