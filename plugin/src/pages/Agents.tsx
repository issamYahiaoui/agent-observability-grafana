import { EmptyState, Stack, TextLink, type Column } from '@grafana/ui';
import React, { useCallback, useMemo } from 'react';

import { searchAll } from '../api';
import { ErrorRate, latencyColumns } from '../components/columns';
import { DataTable } from '../components/DataTable';
import { SearchNotice } from '../components/Notice';
import { Page } from '../components/Page';
import { conversationsUrl } from '../constants';
import { formatCost, formatCount } from '../domain/format';
import { agentStats, type AgentStats } from '../domain/stats';
import { useLoad, usePageRange } from '../hooks';
import { useSources } from '../settings';

const headerTooltips = {
  version: { content: 'The version the agent reports, or else a hash of its instructions and tools.' },
  count: { content: 'Every time the agent was invoked, also by another agent.' },
  errors: { content: 'Share of runs that ended in an error. A failed tool call alone does not count.' },
  cost: { content: "The agent's own model calls. Sub-agents have their own row." },
};

function Agents() {
  const { tempo, loki, prometheus } = useSources();
  const pageRange = usePageRange();
  const { range, timeRange } = pageRange;
  const loaded = useLoad(
    useCallback(async () => {
      const result = await searchAll({ tempo, loki, prometheus }, range);
      return { result, agents: agentStats(result.spans) };
    }, [tempo, loki, prometheus, range])
  );
  const columns = useMemo(() => {
    const [from, to] = [timeRange.raw.from, timeRange.raw.to].map((t) =>
      typeof t === 'string' ? t : String(t.valueOf())
    );
    const list: Array<Column<AgentStats>> = [
      {
        id: 'agent',
        header: 'Agent',
        sortType: 'string',
        cell: ({ row: { original: a } }) => (
          <TextLink href={conversationsUrl({ agent: a.agent, from, to })} inline={false}>
            {a.agent}
          </TextLink>
        ),
      },
      { id: 'version', header: 'Version', sortType: 'string' },
      { id: 'count', header: 'Runs', sortType: 'number', cell: ({ row }) => formatCount(row.original.count) },
      {
        id: 'errors',
        header: 'Error rate',
        sortType: (a, b) => a.original.errors / a.original.count - b.original.errors / b.original.count,
        cell: ({ row: { original: a } }) => <ErrorRate {...a} />,
      },
      {
        id: 'cost',
        header: 'Cost',
        sortType: (a, b) => (a.original.cost.usd ?? -1) - (b.original.cost.usd ?? -1),
        cell: ({ row }) => formatCost(row.original.cost),
      },
      ...latencyColumns,
    ];
    return list;
  }, [timeRange]);

  return (
    <Page pageRange={pageRange} loaded={loaded}>
      {({ result, agents }) =>
        agents.length === 0 ? (
          <EmptyState variant="not-found" message="No agent runs in this time range">
            Choose a longer time range, or point an agent at the Beacon collector to see its runs here.
          </EmptyState>
        ) : (
          <Stack direction="column" gap={2}>
            <SearchNotice result={result} />
            <DataTable
              label="Agents"
              columns={columns}
              data={agents}
              getRowId={(a) => JSON.stringify([a.agent, a.version])}
              textColumns={2}
              headerTooltips={headerTooltips}
            />
          </Stack>
        )
      }
    </Page>
  );
}

export default Agents;
