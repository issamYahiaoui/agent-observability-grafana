import { readScores } from './scores';

const line = (stream: Record<string, string>, at: string) => ({
  stream: { trace_id: 't1', gen_ai_evaluation_name: 'answers_question', gen_ai_evaluation_score_value: '1', ...stream },
  values: [[at, 'text'] as [string, string]],
});
const read = (...result: Array<ReturnType<typeof line>>) => readScores([{ data: { result } }]);

describe('scores', () => {
  it('keeps the newest score of each name, with who gave it', () => {
    const judged = {
      gen_ai_evaluation_score_value: '0',
      gen_ai_evaluation_score_label: 'fail',
      gen_ai_evaluation_explanation: 'It asks for the city again.',
      beacon_evaluation_model: 'my-model',
    };
    const scores = read(
      line(judged, '1797705885650111187'),
      line({}, '1797705885650111186'),
      line({ gen_ai_evaluation_name: 'a_test' }, '1')
    );
    expect(scores.get('t1')).toEqual([
      { name: 'a_test', value: 1 },
      {
        name: 'answers_question',
        value: 0,
        label: 'fail',
        explanation: 'It asks for the city again.',
        model: 'my-model',
      },
    ]);
  });

  it('skips lines without a score', () => {
    expect(read(line({ gen_ai_evaluation_score_value: 'high' }, '1'), line({ trace_id: '' }, '1')).size).toBe(0);
  });
});
