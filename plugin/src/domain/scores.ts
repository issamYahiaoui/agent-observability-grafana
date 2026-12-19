import type { LokiResponse } from './messages';

/** One evaluation of a run: by a judge model, or by a replayed test. */
export interface Score {
  name: string;
  value: number;
  label?: string;
  explanation?: string;
  /** The model that judged. Tests have none. */
  model?: string;
}

/** Scores by trace id. The newest one of each name counts. */
export function readScores(responses: LokiResponse[]): Map<string, Score[]> {
  const newest = new Map<string, { traceId: string; at: string; score: Score }>();
  for (const { stream, values } of responses.flatMap((r) => r.data.result)) {
    const name = stream.gen_ai_evaluation_name;
    const value = Number(stream.gen_ai_evaluation_score_value ?? NaN);
    if (!name || !stream.trace_id || !Number.isFinite(value)) {
      continue;
    }
    const score = {
      name,
      value,
      label: stream.gen_ai_evaluation_score_label,
      explanation: stream.gen_ai_evaluation_explanation,
      model: stream.beacon_evaluation_model,
    };
    for (const [at] of values) {
      const key = `${stream.trace_id}/${name}`;
      // Nanosecond timestamps all have 19 digits, so they compare as text.
      if (at >= (newest.get(key)?.at ?? '')) {
        newest.set(key, { traceId: stream.trace_id, at, score });
      }
    }
  }
  const byTrace = new Map<string, Score[]>();
  for (const { traceId, score } of [...newest.values()].sort((a, b) => a.score.name.localeCompare(b.score.name))) {
    byTrace.set(traceId, [...(byTrace.get(traceId) ?? []), score]);
  }
  return byTrace;
}
