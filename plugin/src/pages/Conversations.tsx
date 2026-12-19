import {
  Alert,
  Combobox,
  EmptyState,
  InlineField,
  InlineSwitch,
  Stack,
  Text,
  TextLink,
  type Column,
} from '@grafana/ui';
import React, { useCallback, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';

import { ANY_FINDING, errorText, loadFindings, searchRuns, tagValues, type Filters } from '../api';
import { DataTable } from '../components/DataTable';
import { Failure } from '../components/Failure';
import { formatTime, SearchNotice } from '../components/Notice';
import { Page } from '../components/Page';
import { conversationUrl } from '../constants';
import { groupConversations, groupRuns, type Conversation } from '../domain/conversations';
import { ruleName, RULES, type Finding } from '../domain/findings';
import { formatCost, formatCount, formatDuration } from '../domain/format';
import { useLoad, usePageRange } from '../hooks';
import { useSources } from '../settings';

const FILTERS = [
  { name: 'agent', label: 'Agent', attribute: 'span.gen_ai.agent.name' },
  { name: 'model', label: 'Model', attribute: 'span.gen_ai.request.model' },
  { name: 'source', label: 'Source', attribute: 'span.beacon.source' },
  { name: 'service', label: 'Service', attribute: 'resource.service.name' },
] as const;

/** A conversation with what Beacon's rules found in its runs. */
type Listed = Conversation & { findings: Finding[] };

const FINDING_OPTIONS = [
  { value: ANY_FINDING, label: 'Any finding' },
  ...Object.entries(RULES).map(([value, label]) => ({ value, label })),
];

const linkTo = ({ id, runs, start, end }: Conversation) =>
  conversationUrl(id ? { id } : { trace: runs[0].traceId }, start, end);

const columns: Array<Column<Listed>> = [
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
  {
    id: 'findings',
    header: 'Findings',
    sortType: (a, b) => a.original.findings.length - b.original.findings.length,
    cell: ({ row: { original: c } }) =>
      c.findings.length > 0 ? [...new Set(c.findings.map((f) => ruleName(f.rule)))].join(', ') : 'None',
  },
];

const tokens = (c: Conversation) => c.inputTokens + c.outputTokens;

const headerTooltips = {
  runs: { content: '"Single run" means the agent sent no conversation id, so the run is listed on its own.' },
  duration: { content: 'Time spent in runs, without the pauses between them.' },
  tokens: { content: 'Input and output tokens of all model calls.' },
  cost: { content: 'From the price table in the collector. Unknown when the model is not in it.' },
  errors: { content: 'Steps that failed, such as a tool call or a model call.' },
  findings: { content: 'What Beacon noticed about a finished run, such as a loop or a missing answer.' },
};

const nav = { text: 'Conversations' };
const newestFirst = [{ id: 'start', desc: true }];

function Conversations() {
  const sources = useSources();
  const pageRange = usePageRange();
  const { range } = pageRange;
  const [params, setParams] = useSearchParams();
  const [agent, model, source, service] = FILTERS.map((f) => params.get(f.name) || undefined);
  const errors = params.get('errors') === 'true';
  const finding = params.get('finding') || undefined;
  const filters: Filters = useMemo(
    () => ({ agent, model, source, service, errors, finding }),
    [agent, model, source, service, errors, finding]
  );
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
      const from = { tempo, loki, prometheus };
      const [result, findings] = await Promise.all([
        searchRuns(from, range, filters),
        loadFindings(from, range).catch((error) => ({ found: new Map<string, Finding[]>(), error: errorText(error) })),
      ]);
      const conversations: Listed[] = groupConversations(groupRuns(result.spans)).map((c) => ({
        ...c,
        findings: c.runs.flatMap((r) => findings.found.get(r.traceId) ?? []),
      }));
      return { result, conversations, findingsError: 'error' in findings ? findings.error : undefined };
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
          <InlineField label="Finding" htmlFor="filter-finding" shrink>
            <Combobox
              id="filter-finding"
              width={24}
              placeholder="All"
              isClearable
              value={finding ?? null}
              options={FINDING_OPTIONS}
              onChange={(option) => setFilter('finding', option?.value)}
            />
          </InlineField>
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
      {({ result, conversations, findingsError }) =>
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
            {findingsError !== undefined && (
              <Alert severity="warning" title="Findings could not be read from Loki" bottomSpacing={0}>
                {findingsError}
              </Alert>
            )}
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
