import pluginJson from './plugin.json';

export const PLUGIN_BASE_URL = `/a/${pluginJson.id}`;

/** Uid of the "Agent run drill-down" dashboard in ops/grafana/dashboards. */
const RUN_DASHBOARD = 'beacon-run';

export const conversationsUrl = (query: Record<string, string> = {}) =>
  `${PLUGIN_BASE_URL}/conversations?${new URLSearchParams(query)}`;

const DAY = 24 * 3600 * 1000;

/**
 * A conversation, or the one a trace belongs to. `step` marks and scrolls to one step. The link holds fixed
 * times with a day around them, so that it also finds the runs before and after, and still works later.
 */
export const conversationUrl = (
  query: { id: string } | { trace: string; step?: string },
  start: number,
  end: number
) => {
  const times = { from: String(Math.floor(start - DAY)), to: String(Math.ceil(end + DAY)) };
  return `${PLUGIN_BASE_URL}/conversation?${new URLSearchParams({ ...query, ...times })}`;
};

export const runDashboardUrl = (traceId: string, from: number, to: number) =>
  `/d/${RUN_DASHBOARD}?${new URLSearchParams({ 'var-trace_id': traceId, from: String(from), to: String(to) })}`;

export const traceUrl = (tempoUid: string, traceId: string, from: number, to: number) => {
  const datasource = { type: 'tempo', uid: tempoUid };
  const pane = {
    datasource: tempoUid,
    queries: [{ refId: 'A', datasource, queryType: 'traceql', query: traceId }],
    range: { from: String(from), to: String(to) },
  };
  return `/explore?${new URLSearchParams({ schemaVersion: '1', panes: JSON.stringify({ trace: pane }) })}`;
};
