import type { LokiResponse } from './messages';

/** What Beacon's failure rules look for, in the words the pages use. */
export const RULES: Record<string, string> = {
  repeated_tool_call: 'Repeated tool call',
  repeated_tool_failure: 'Tool kept failing',
  no_answer: 'No answer',
  cost_budget: 'Over the cost budget',
  step_budget: 'Too many steps',
  context_limit: 'Context nearly full',
};

export const ruleName = (rule: string) => RULES[rule] ?? rule;

/** One reason a run went wrong. */
export interface Finding {
  traceId: string;
  spanId: string;
  rule: string;
  title: string;
  detail: string;
  /** The user got no answer, or only a warning. */
  failed: boolean;
}

/** Findings by trace id. A finding that was written twice counts once; lines of another shape are skipped. */
export function readFindings(responses: LokiResponse[]): Map<string, Finding[]> {
  const found = new Map<string, Finding>();
  for (const { stream, values } of responses.flatMap((r) => r.data.result)) {
    for (const [, line] of values) {
      try {
        const body: Record<string, unknown> | null = JSON.parse(line);
        const traceId = stream.trace_id;
        if (body?.v === 1 && traceId && typeof body.rule === 'string' && typeof body.title === 'string') {
          const spanId = String(body.span_id ?? '');
          found.set(`${traceId}/${body.rule}/${spanId}`, {
            traceId,
            spanId,
            rule: body.rule,
            title: body.title,
            detail: String(body.detail ?? ''),
            failed: body.severity === 'fail',
          });
        }
      } catch {
        // Not a line of Beacon's: someone else writes to this stream.
      }
    }
  }
  const byTrace = new Map<string, Finding[]>();
  for (const finding of found.values()) {
    byTrace.set(finding.traceId, [...(byTrace.get(finding.traceId) ?? []), finding]);
  }
  return byTrace;
}
