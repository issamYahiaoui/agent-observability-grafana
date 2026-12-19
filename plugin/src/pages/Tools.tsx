import { Alert, EmptyState, Stack, Text, TextLink, type Column } from '@grafana/ui';
import React, { useCallback } from 'react';

import { latestToolFailures, loadTools } from '../api';
import { ErrorRate, latencyColumns } from '../components/columns';
import { DataTable } from '../components/DataTable';
import { formatTime, SearchNotice } from '../components/Notice';
import { Page } from '../components/Page';
import { conversationUrl } from '../constants';
import { errorText, formatCount, formatDuration } from '../domain/format';
import type { Span } from '../domain/spans';
import type { ToolStats } from '../domain/stats';
import { useLoad, usePageRange } from '../hooks';
import { useSources } from '../settings';

const LATEST_FAILURES = 20;

const toolColumns: Array<Column<ToolStats>> = [
  { id: 'tool', header: 'Tool', sortType: 'string' },
  { id: 'count', header: 'Calls', sortType: 'number', cell: ({ row }) => formatCount(row.original.count) },
  {
    id: 'errors',
    header: 'Error rate',
    sortType: (a, b) => a.original.errors / a.original.count - b.original.errors / b.original.count,
    cell: ({ row: { original: t } }) => <ErrorRate {...t} />,
  },
  ...latencyColumns,
];

const failureColumns: Array<Column<Span>> = [
  {
    id: 'start',
    header: 'Time',
    sortType: 'number',
    cell: ({ row: { original: s } }) => (
      <TextLink href={conversationUrl({ trace: s.traceId, step: s.id }, s.start, s.start + s.duration)} inline={false}>
        {formatTime(s.start)}
      </TextLink>
    ),
  },
  { id: 'tool', header: 'Tool', sortType: 'string' },
  { id: 'service', header: 'Service', sortType: 'string' },
  {
    id: 'error',
    header: 'Reason',
    cell: ({ row: { original: s } }) => errorText(s),
  },
  { id: 'duration', header: 'Duration', sortType: 'number', cell: ({ row }) => formatDuration(row.original.duration) },
];

const newestFirst = [{ id: 'start', desc: true }];

function Tools() {
  const { tempo, loki, prometheus } = useSources();
  const pageRange = usePageRange();
  const { range } = pageRange;
  const loaded = useLoad(
    useCallback(async () => {
      const sources = { tempo, loki, prometheus };
      const [tools, failures] = await Promise.all([
        loadTools(sources, range),
        latestToolFailures(sources, range, LATEST_FAILURES),
      ]);
      return { ...tools, failures };
    }, [tempo, loki, prometheus, range])
  );

  return (
    <Page pageRange={pageRange} loaded={loaded}>
      {({ tools, fromMetrics, spans, partialRuns, failures }) =>
        tools.length === 0 ? (
          <EmptyState variant="not-found" message="No tool calls in this time range">
            Choose a longer time range, or run an agent that uses tools.
          </EmptyState>
        ) : (
          <Stack direction="column" gap={4}>
            <Stack direction="column" gap={2}>
              <SearchNotice result={{ spans, cut: false, partialRuns }} />
              {fromMetrics && (
                <Alert severity="info" title="Numbers from metrics" bottomSpacing={0}>
                  There are too many runs in this time range to read one by one, so calls and latency are estimated from
                  Prometheus, as on the overview dashboard. Calls of rarely used tools can be missing.
                </Alert>
              )}
              <DataTable label="Tools" columns={toolColumns} data={tools} getRowId={(t) => t.tool} textColumns={1} />
            </Stack>
            <Stack direction="column" gap={1}>
              <Text element="h2" variant="h4">
                Latest failures
              </Text>
              {failures.length === 0 ? (
                <Text color="secondary">No tool call failed in this time range.</Text>
              ) : (
                <DataTable
                  label="Latest failures"
                  columns={failureColumns}
                  data={failures}
                  getRowId={(s) => `${s.traceId}/${s.id}`}
                  textColumns={4}
                  initialSortBy={newestFirst}
                />
              )}
            </Stack>
          </Stack>
        )
      }
    </Page>
  );
}

export default Tools;
