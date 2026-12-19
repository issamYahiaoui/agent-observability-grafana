import { Combobox, EmptyState, InlineField, InlineSwitch, Stack, Text, TextLink, type Column } from '@grafana/ui';
import React, { useCallback, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';

import { searchRuns, tagValues, type Filters } from '../api';
import { DataTable } from '../components/DataTable';
import { Failure } from '../components/Failure';
import { formatTime, SearchNotice } from '../components/Notice';
import { Page } from '../components/Page';
import { conversationUrl } from '../constants';
import { groupConversations, groupRuns, type Conversation } from '../domain/conversations';
import { formatCost, formatCount, formatDuration } from '../domain/format';
import { useLoad, usePageRange } from '../hooks';
import { useSources } from '../settings';

const FILTERS = [
  { name: 'agent', label: 'Agent', attribute: 'span.gen_ai.agent.name' },
  { name: 'model', label: 'Model', attribute: 'span.gen_ai.request.model' },
  { name: 'source', label: 'Source', attribute: 'span.beacon.source' },
] as const;

const linkTo = ({ id, runs, start, end }: Conversation) =>
  conversationUrl(id ? { id } : { trace: runs[0].traceId }, start, end);

const columns: Array<Column<Conversation>> = [
  {
    id: 'start',
    header: 'Start',
    sortType: 'number',
    cell: ({ row: { original: c } }) => (
      <TextLink href={linkTo(c)} inline={false}>
        {formatTime(c.start)}
      </TextLink>
    ),
  },
  {
    id: 'agents',
    header: 'Agent',
    sortType: (a, b) => a.original.agents[0].localeCompare(b.original.agents[0]),
    cell: ({ row: { original: c } }) => c.agents.join(', '),
  },
  {
    id: 'runs',
    header: 'Runs',
    sortType: (a, b) => a.original.runs.length - b.original.runs.length,
    cell: ({ row: { original: c } }) => (c.id ? formatCount(c.runs.length) : <Text color="secondary">Single run</Text>),
  },
  {
    id: 'duration',
    header: 'Duration',
    sortType: 'number',
    cell: ({ row: { original: c } }) => formatDuration(c.duration),
  },
  {
    id: 'tokens',
    header: 'Tokens',
    sortType: (a, b) => tokens(a.original) - tokens(b.original),
    cell: ({ row: { original: c } }) => formatCount(tokens(c)),
  },
  {
    id: 'cost',
    header: 'Cost',
    sortType: (a, b) => (a.original.cost.usd ?? -1) - (b.original.cost.usd ?? -1),
    cell: ({ row: { original: c } }) => formatCost(c.cost),
  },
  {
    id: 'errors',
    header: 'Errors',
    sortType: 'number',
    cell: ({ row: { original: c } }) => (c.errors > 0 ? <Failure>{`${c.errors} failed`}</Failure> : 'None'),
  },
];

const tokens = (c: Conversation) => c.inputTokens + c.outputTokens;

const headerTooltips = {
  runs: { content: '"Single run" means the agent sent no conversation id, so the run is listed on its own.' },
  duration: { content: 'Time spent in runs, without the pauses between them.' },
  tokens: { content: 'Input and output tokens of all model calls.' },
  cost: { content: 'From the price table in the collector. Unknown when the model is not in it.' },
  errors: { content: 'Steps that failed, such as a tool call or a model call.' },
};

const nav = { text: 'Conversations' };
const newestFirst = [{ id: 'start', desc: true }];

function Conversations() {
  const sources = useSources();
  const pageRange = usePageRange();
  const { range } = pageRange;
  const [params, setParams] = useSearchParams();
  const [agent, model, source] = FILTERS.map((f) => params.get(f.name) || undefined);
  const errors = params.get('errors') === 'true';
  const filters: Filters = useMemo(() => ({ agent, model, source, errors }), [agent, model, source, errors]);
  const filtered = Object.values(filters).some(Boolean);

  const setFilter = (name: keyof Filters, value: string | undefined) =>
    setParams((now) => {
      const next = new URLSearchParams(now);
      if (value) {
        next.set(name, value);
      } else {
        next.delete(name);
      }
      return next;
    });

  const { tempo, loki, prometheus } = sources;
  const loaded = useLoad(
    useCallback(async () => {
      const result = await searchRuns({ tempo, loki, prometheus }, range, filters);
      return { result, conversations: groupConversations(groupRuns(result.spans)) };
    }, [tempo, loki, prometheus, range, filters])
  );

  return (
    <Page
      nav={nav}
      pageRange={pageRange}
      loaded={loaded}
      toolbar={
        <Stack gap={1} wrap="wrap">
          {FILTERS.map(({ name, label, attribute }) => (
            <InlineField key={name} label={label} htmlFor={`filter-${name}`} shrink>
              <Combobox
                id={`filter-${name}`}
                width={24}
                placeholder="All"
                isClearable
                value={params.get(name)}
                options={async (typed) =>
                  (await tagValues(sources, attribute, range))
                    .filter((value) => value.toLowerCase().includes(typed.toLowerCase()))
                    .map((value) => ({ value }))
                }
                onChange={(option) => setFilter(name, option?.value)}
              />
            </InlineField>
          ))}
          <InlineSwitch
            id="filter-errors"
            label="Errors only"
            showLabel
            value={errors}
            onChange={(e) => setFilter('errors', e.currentTarget.checked ? 'true' : undefined)}
          />
        </Stack>
      }
    >
      {({ result, conversations }) =>
        conversations.length === 0 ? (
          <EmptyState
            variant="not-found"
            message={filtered ? 'No conversations match these filters' : 'No conversations in this time range'}
          >
            {filtered
              ? 'Remove a filter or choose a longer time range.'
              : 'Choose a longer time range, or point an agent at the Beacon collector to see its runs here.'}
          </EmptyState>
        ) : (
          <Stack direction="column" gap={2}>
            <SearchNotice result={result} />
            <DataTable
              label="Conversations"
              columns={columns}
              data={conversations}
              getRowId={(c) => c.key}
              textColumns={2}
              headerTooltips={headerTooltips}
              initialSortBy={newestFirst}
            />
          </Stack>
        )
      }
    </Page>
  );
}

export default Conversations;
