import { css } from '@emotion/css';
import { locationUtil, type GrafanaTheme2 } from '@grafana/data';
import { Alert, ClipboardButton, EmptyState, LinkButton, Stack, Text, TextLink, useStyles2 } from '@grafana/ui';
import React, { useCallback, useMemo, type ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';

import { loadConversation, MAX_RUNS, type ConversationData } from '../api';
import { Failure } from '../components/Failure';
import { formatTime } from '../components/Notice';
import { Page } from '../components/Page';
import { MessageView, Steps } from '../components/StepView';
import { conversationsUrl, conversationUrl, runDashboardUrl, traceUrl } from '../constants';
import { groupConversations, type Totals } from '../domain/conversations';
import type { Finding } from '../domain/findings';
import { formatCost, formatCount, formatDuration, plural } from '../domain/format';
import type { Score } from '../domain/scores';
import { isToolCall } from '../domain/spans';
import { buildTranscript, type RunTranscript } from '../domain/transcript';
import { useLoad, usePageRange } from '../hooks';
import { useSources } from '../settings';

const nav = { text: 'Conversation', parentItem: { text: 'Conversations', url: conversationsUrl() } };

const summary = (t: Totals & { duration: number }) => [
  { label: 'Duration', value: formatDuration(t.duration) },
  { label: 'Tokens', value: `${formatCount(t.inputTokens)} in, ${formatCount(t.outputTokens)} out` },
  { label: 'Cost', value: formatCost(t.cost) },
  { label: 'Errors', value: t.errors > 0 ? <Failure>{`${t.errors} failed`}</Failure> : 'None' },
];

function Conversation() {
  const { tempo, loki, prometheus } = useSources();
  const [params] = useSearchParams();
  const id = params.get('id') ?? undefined;
  const trace = params.get('trace') ?? undefined;
  const hasRange = params.has('from');
  const pageRange = usePageRange('now-24h');
  const { range } = pageRange;
  const loaded = useLoad(
    useCallback(
      () =>
        // A trace brings its own time, so its conversation is searched around it unless a range is chosen.
        loadConversation({ tempo, loki, prometheus }, { id, trace }, id || hasRange ? range : undefined),
      [tempo, loki, prometheus, id, trace, hasRange, range]
    )
  );

  return (
    <Page
      nav={nav}
      pageRange={pageRange}
      loaded={loaded}
      subTitle={
        loaded.data &&
        (loaded.data.id ?? 'Single run: the agent sent no conversation id, so this run is shown on its own.')
      }
    >
      {(data) =>
        data.runs.length === 0 ? (
          <EmptyState variant="not-found" message="This conversation was not found">
            Choose a longer time range. Tempo may also have deleted its runs, or not stored them yet.
          </EmptyState>
        ) : (
          <Transcript data={data} tempo={tempo} selected={params.get('step') ?? undefined} />
        )
      }
    </Page>
  );
}

interface TranscriptProps {
  data: ConversationData;
  tempo: string;
  selected?: string;
}

function Transcript({ data, tempo, selected }: TranscriptProps) {
  const s = useStyles2(getStyles);
  const { runs, owner, tapeScopes, messages, findings, scores, messagesError, cut, linesCut, unreadable } = data;
  const conversation = groupConversations(runs)[0];
  const transcripts = useMemo(() => buildTranscript(runs, owner, messages), [runs, owner, messages]);
  return (
    <div className={s.transcript}>
      <Facts
        items={[
          { label: 'Agent', value: conversation.agents.join(', ') },
          { label: 'Runs', value: formatCount(runs.length) },
          ...summary(conversation),
        ]}
      />
      {cut && (
        <Alert severity="warning" title="Some runs are not shown" bottomSpacing={0}>
          This conversation has more than {MAX_RUNS} runs in this time range. Only the newest ones, and the one you
          opened, are shown. Choose another time range to see the others.
        </Alert>
      )}
      {messagesError !== undefined && (
        <Alert severity="error" title="Messages could not be read from Loki" bottomSpacing={0}>
          {messagesError}. The steps below come from Tempo.
        </Alert>
      )}
      {(linesCut || unreadable > 0) && (
        <Alert severity="warning" title="Some messages are missing" bottomSpacing={0}>
          {linesCut && 'This conversation has more messages than one page can load. The latest ones are not shown. '}
          {unreadable > 0 && `${plural(unreadable, 'line')} in Loki could not be read.`}
        </Alert>
      )}
      {messages.length === 0 && messagesError === undefined && (
        <Alert severity="info" title="No messages were recorded" bottomSpacing={0}>
          Only the steps are shown. Beacon does not record what agents and users say unless you ask for it: set{' '}
          <code>BEACON_CAPTURE_CONTENT=true</code> for the collector and restart it. Runs from then on include their
          messages, and anyone who can query this Loki data source can read them.
        </Alert>
      )}
      {transcripts.map((t, i) => (
        <RunView
          key={t.run.traceId}
          number={i + 1}
          transcript={t}
          findings={findings.get(t.run.traceId) ?? []}
          scores={scores.get(t.run.traceId) ?? []}
          tapeScope={tapeScopes.get(t.run.traceId)}
          tempo={tempo}
          selected={selected}
        />
      ))}
    </div>
  );
}

interface RunViewProps {
  number: number;
  transcript: RunTranscript;
  findings: Finding[];
  scores: Score[];
  tapeScope?: string;
  tempo: string;
  selected?: string;
}

const MINUTE = 60_000;

function RunView({ number, transcript, findings, scores, tapeScope, tempo, selected }: RunViewProps) {
  const { run, steps, loose } = transcript;
  const s = useStyles2(getStyles);
  const [from, to] = [Math.floor(run.start - MINUTE), Math.ceil(run.end + MINUTE)];
  const name = `Run ${number}`;
  const links = [
    { text: 'Trace', icon: 'compass' as const, url: traceUrl(tempo, run.traceId, from, to) },
    { text: 'Dashboard', icon: 'apps' as const, url: runDashboardUrl(run.traceId, from, to) },
  ];
  return (
    <section aria-label={name} className={s.run}>
      <header className={s.runHeader}>
        <Stack direction="column" gap={0.5}>
          <Text element="h2" variant="h4">
            {name}
          </Text>
          <Text color="secondary" variant="bodySmall" tabular>
            {formatTime(run.start)}
          </Text>
        </Stack>
        <Stack gap={1}>
          {links.map(({ text, icon, url }) => (
            <LinkButton
              key={text}
              size="sm"
              variant="secondary"
              icon={icon}
              href={locationUtil.assureBaseUrl(url)}
              aria-label={`${text} of ${name.toLowerCase()}`}
            >
              {text}
            </LinkButton>
          ))}
        </Stack>
      </header>
      <Facts items={[...summary(run), ...(tapeScope ? [{ label: 'Tape scope', value: tapeScope }] : [])]} />
      {findings.map((f) => (
        <Alert
          key={`${f.rule}/${f.spanId}`}
          severity={f.failed ? 'error' : 'warning'}
          title={f.title}
          bottomSpacing={0}
        >
          {f.detail}{' '}
          <TextLink inline href={conversationUrl({ trace: run.traceId, step: f.spanId }, run.start, run.end)}>
            Go to the step
          </TextLink>
        </Alert>
      ))}
      {(findings.length > 0 || run.spans.some((span) => isToolCall(span) && span.error)) && (
        <ExportCommand traceId={run.traceId} />
      )}
      {scores.length > 0 && <Scores scores={scores} />}
      <Steps steps={steps} selected={selected} />
      {loose.length > 0 && (
        <>
          <Text color="secondary">Tempo no longer has the steps these messages belong to.</Text>
          {loose.map((m) => (
            <MessageView key={m.id} message={m} />
          ))}
        </>
      )}
    </section>
  );
}

function Scores({ scores }: { scores: Score[] }) {
  const s = useStyles2(getStyles);
  return (
    <section aria-label="Scores" className={s.scores}>
      {scores.map(({ name, value, label, explanation, model }) => (
        <div key={name}>
          <Text>
            {name}:{' '}
            {label === 'fail' ? <Failure>{`${value} (fail)`}</Failure> : `${value}${label ? ` (${label})` : ''}`}
          </Text>{' '}
          <Text color="secondary">
            {explanation} {model && `Judged by ${model}.`}
          </Text>
        </div>
      ))}
    </section>
  );
}

function ExportCommand({ traceId }: { traceId: string }) {
  const s = useStyles2(getStyles);
  const command = `beacon export-test ${traceId}`;
  return (
    <div className={s.command}>
      <Text color="secondary">Turn this run into a test that fails until the agent is fixed:</Text>
      <code>{command}</code>
      <ClipboardButton size="sm" variant="secondary" icon="copy" getText={() => command}>
        Copy
      </ClipboardButton>
    </div>
  );
}

function Facts({ items }: { items: Array<{ label: string; value: ReactNode }> }) {
  const s = useStyles2(getStyles);
  return (
    <dl className={s.facts}>
      {items.map(({ label, value }) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const getStyles = (theme: GrafanaTheme2) => ({
  transcript: css({ display: 'flex', flexDirection: 'column', gap: theme.spacing(2) }),
  run: css({
    display: 'flex',
    flexDirection: 'column',
    gap: theme.spacing(2),
    padding: theme.spacing(2),
    border: `1px solid ${theme.colors.border.weak}`,
    borderRadius: theme.shape.radius.default,
    minWidth: 0,
  }),
  runHeader: css({
    display: 'flex',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    gap: theme.spacing(1),
  }),
  command: css({
    display: 'flex',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: theme.spacing(1),
    code: { overflowWrap: 'anywhere', whiteSpace: 'normal' },
  }),
  scores: css({ display: 'flex', flexDirection: 'column', gap: theme.spacing(0.5), overflowWrap: 'anywhere' }),
  facts: css({
    display: 'flex',
    flexWrap: 'wrap',
    gap: theme.spacing(1, 3),
    margin: 0,
    dt: { color: theme.colors.text.secondary, fontSize: theme.typography.bodySmall.fontSize, fontWeight: 'normal' },
    dd: { margin: 0 },
  }),
});

export default Conversation;
