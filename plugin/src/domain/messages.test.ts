import { lokiResponse } from '../../fixtures';
import { LONG_ANSWER } from '../../tests/seed';
import { prettyJson, readMessages, type LokiResponse } from './messages';

const response = (...lines: Array<[Record<string, string>, string]>): LokiResponse => ({
  data: { result: lines.map(([stream, line]) => ({ stream, values: [['1797696000000000000', line]] })) },
});

describe('messages', () => {
  it('joins the parts of a long message, whatever order they come in', () => {
    const { messages, unreadable } = readMessages([lokiResponse]);
    const long = messages.filter((m) => m.content.startsWith('Your refund'));
    expect(long).toHaveLength(1);
    expect(long[0].content).toBe(LONG_ANSWER);
    expect(long[0].missingParts).toBe(0);
    expect(unreadable).toBe(0);
  });

  it('counts a line once when two pages of a query both return it', () => {
    const once = readMessages([lokiResponse]).messages;
    expect(readMessages([lokiResponse, lokiResponse]).messages).toEqual(once);
  });

  it('says how many parts are missing', () => {
    const body = { v: 1, id: 'a', kind: 'message', role: 'user', direction: 'input', seq: 0, content: 'x' };
    const { messages } = readMessages([
      response([{ trace_id: 't', span_id: 's', part: '2', parts: '3' }, JSON.stringify(body)]),
    ]);
    expect(messages[0].missingParts).toBe(2);
  });

  it('counts lines it cannot read and keeps the others', () => {
    const labels = { trace_id: 't', span_id: 's' };
    const { messages, unreadable } = readMessages([
      response(
        [labels, 'not json'],
        [labels, 'null'],
        [labels, '{"v":2,"id":"a","kind":"message"}'],
        [labels, '{"v":1,"id":"a","kind":"message","content":"kept"}']
      ),
    ]);
    expect(messages.map((m) => m.content)).toEqual(['kept']);
    expect(unreadable).toBe(3);
  });

  it('indents JSON but never changes what it says', () => {
    expect(prettyJson('{"a":[1,2]}')).toBe('{\n  "a": [\n    1,\n    2\n  ]\n}');
    expect(prettyJson('plain text')).toBe('plain text');
    expect(prettyJson('{"cut off')).toBe('{"cut off');
    expect(prettyJson('{"id":12345678901234567890}')).toBe('{"id":12345678901234567890}');
  });
});
