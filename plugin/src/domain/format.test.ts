import { errorText, formatDuration, formatShare, formatUsd, operationName, plural } from './format';

describe('format', () => {
  it.each([
    [0.4, '0 ms'],
    [950, '950 ms'],
    [1200, '1.2 s'],
    [59_940, '59.9 s'],
    [59_960, '1 min 0 s'],
    [125_000, '2 min 5 s'],
    [3_720_000, '1 h 2 min'],
  ])('formats %d ms as %s', (ms, text) => expect(formatDuration(ms)).toBe(text));

  it.each([
    [0, '$0.00'],
    [0.0000258, '$0.000026'],
    [0.00896, '$0.0090'],
    [0.5, '$0.5000'],
    [12.345, '$12.35'],
  ])('formats %d dollars as %s', (usd, text) => expect(formatUsd(usd)).toBe(text));

  it('writes shares, counts and names in words', () => {
    expect(formatShare(1, 3)).toBe('33.3%');
    expect(formatShare(0, 0)).toBe('0%');
    expect(plural(1, 'run')).toBe('1 run');
    expect(plural(2000, 'run')).toBe('2,000 runs');
    expect(operationName('generate_content')).toBe('Model call');
    expect(operationName('create_agent')).toBe('Create agent');
    expect(errorText({ error: '_OTHER' })).toBe('Failed');
    expect(errorText({ error: 'TimeoutError', errorMessage: 'no answer' })).toBe('Failed: TimeoutError (no answer)');
  });
});
