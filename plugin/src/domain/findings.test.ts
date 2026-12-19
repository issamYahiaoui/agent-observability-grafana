import { readFindings } from './findings';

const line = (rule: string, span: string, extra = {}) =>
  JSON.stringify({ v: 1, rule, title: `${rule} title`, detail: 'why', span_id: span, severity: 'warn', ...extra });

const response = (...lines: string[]) => ({
  data: { result: [{ stream: { trace_id: 't1' }, values: lines.map((l): [string, string] => ['1', l]) }] },
});

test('counts a finding once and skips lines of another shape', () => {
  const twice = line('no_answer', 's1', { severity: 'fail' });
  const found = readFindings([
    response(twice, twice, line('cost_budget', 's2')),
    response('not json', '{"v":2}', 'null'),
  ]);
  expect([...found.keys()]).toEqual(['t1']);
  expect(found.get('t1')?.map((f) => [f.rule, f.spanId, f.failed])).toEqual([
    ['no_answer', 's1', true],
    ['cost_budget', 's2', false],
  ]);
});
