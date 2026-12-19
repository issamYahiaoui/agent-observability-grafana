import { searchSpans } from '../../fixtures';
import { groupConversations, groupRuns, sumCost } from './conversations';
import { formatCost, formatDuration } from './format';

const conversations = groupConversations(groupRuns(searchSpans));

describe('conversations', () => {
  it('adds up the runs of one conversation', () => {
    const seeded = conversations.find((c) => c.id?.startsWith('test-'));
    expect(seeded).toMatchObject({
      agents: ['support_agent', 'policy_agent'],
      inputTokens: 5600,
      outputTokens: 1000,
      errors: 1,
    });
    expect(seeded?.runs.map((r) => formatDuration(r.duration))).toEqual(['5.0 s', '9.0 s']);
    expect(formatDuration(seeded?.duration ?? 0)).toBe('14.0 s');
    // 4,000 and 600 tokens of gpt-4o-mini, 1,600 and 400 of gpt-4o.
    expect(seeded?.cost.usd).toBeCloseTo(0.00896, 10);
  });

  it('lists a run without a conversation id on its own', () => {
    const langgraph = conversations.filter((c) => c.runs[0].spans[0].source === 'langgraph');
    expect(langgraph).toHaveLength(1);
    expect(langgraph[0].id).toBeUndefined();
  });

  it('keeps a step that lacks the conversation id with its run', () => {
    const adk = conversations.find((c) => c.runs[0].spans[0].source === 'gcp.vertex.agent');
    const tool = adk?.runs[0].spans.find((s) => s.tool === 'get_weather');
    expect(tool).toBeDefined();
    expect(tool?.conversation).toBeUndefined();
    expect(adk?.id).toBeDefined();
  });

  it('sorts the newest first', () => {
    const starts = conversations.map((c) => c.start);
    expect(starts).toEqual([...starts].sort((a, b) => b - a));
  });

  it('never shows a missing price as zero', () => {
    const [priced] = searchSpans.filter((s) => s.cost);
    const unpriced = { ...priced, cost: undefined };
    expect(formatCost(sumCost([unpriced]))).toBe('Unknown');
    expect(formatCost(sumCost([priced, unpriced]))).toMatch(/^over \$/);
    expect(sumCost([priced]).partial).toBe(false);
  });
});
