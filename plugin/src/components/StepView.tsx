import { css, cx } from '@emotion/css';
import type { GrafanaTheme2, IconName } from '@grafana/data';
import { Icon, Text, useStyles2 } from '@grafana/ui';
import React, { useEffect, useRef } from 'react';

import { errorText, formatCount, formatDuration, formatUsd, operationName } from '../domain/format';
import { prettyJson, type Message } from '../domain/messages';
import { isToolCall, type Span } from '../domain/spans';
import type { Step } from '../domain/transcript';
import { Expandable } from './Expandable';
import { Failure } from './Failure';

const ICONS: Record<string, IconName> = {
  'Model call': 'ai',
  'Tool call': 'wrench',
  Agent: 'user',
  Workflow: 'sitemap',
};

/** What the step was about: the model, the tool or the agent. */
const subject = (span: Span) =>
  span.tool ?? (span.model && span.operation !== 'invoke_agent' ? span.model : span.agent);

function facts(span: Span): string[] {
  const tokens = span.inputTokens + span.outputTokens > 0;
  return [
    tokens && `${formatCount(span.inputTokens)} tokens in`,
    span.cachedTokens > 0 && `${formatCount(span.cachedTokens)} from cache`,
    tokens && `${formatCount(span.outputTokens)} out`,
    tokens && (span.cost === undefined ? 'cost unknown' : formatUsd(span.cost)),
    formatDuration(span.duration),
  ].filter((fact) => typeof fact === 'string');
}

interface StepProps {
  step: Step;
  /** Span id of the step to mark and scroll to. */
  selected?: string;
}

export function StepView({ step: { span, input, output, asked, children }, selected }: StepProps) {
  const s = useStyles2(getStyles);
  const ref = useRef<HTMLLIElement>(null);
  const isSelected = span.id === selected;
  useEffect(() => {
    if (isSelected) {
      ref.current?.scrollIntoView({ block: 'center' });
    }
  }, [isSelected]);
  const name = operationName(span.operation);
  return (
    <li ref={ref} className={cx(s.step, isSelected && s.selected)} aria-current={isSelected || undefined}>
      <div className={s.header}>
        <span className={s.name}>
          <Icon name={ICONS[name] ?? 'circle'} aria-hidden />
          <Text weight="medium">{name}</Text>
          <span className={s.subject}>{subject(span)}</span>
        </span>
        <Text color="secondary" variant="bodySmall" tabular>
          {facts(span).join(' · ')}
        </Text>
      </div>
      {span.error && <Failure>{errorText(span)}</Failure>}
      {input.map((m) => (
        <MessageView key={m.id} message={m} inToolStep={isToolCall(span)} />
      ))}
      {children.length > 0 && <Steps steps={children} selected={selected} nested />}
      {output.map((m) => (
        <MessageView key={m.id} message={m} inToolStep={isToolCall(span)} />
      ))}
      {asked.length > 0 && <Text color="secondary">Asked for {asked.join(', ')}</Text>}
    </li>
  );
}

export function Steps({ steps, selected, nested }: { steps: Step[]; selected?: string; nested?: boolean }) {
  const s = useStyles2(getStyles);
  return (
    <ol className={cx(s.steps, nested && s.nested)}>
      {steps.map((step) => (
        <StepView key={step.span.id} step={step} selected={selected} />
      ))}
    </ol>
  );
}

const ROLES: Record<string, string> = { system: 'System', user: 'User', assistant: 'Assistant', tool: 'Tool' };

function label({ kind, role, tool }: Message, inToolStep: boolean): string {
  switch (kind) {
    case 'system':
      return 'System prompt';
    case 'reasoning':
      return 'Reasoning';
    case 'tool_call':
      return tool && !inToolStep ? `Call of ${tool}` : 'Arguments';
    case 'tool_result':
      return tool && !inToolStep ? `Result of ${tool}` : 'Result';
    default:
      return ROLES[role] ?? role;
  }
}

export function MessageView({ message, inToolStep = false }: { message: Message; inToolStep?: boolean }) {
  const s = useStyles2(getStyles);
  const isData = message.kind === 'tool_call' || message.kind === 'tool_result';
  const text = isData ? prettyJson(message.content) : message.content;
  const isLead = message.kind === 'system' || message.kind === 'reasoning';
  return (
    <div className={s.message}>
      <Text element="h4" variant="bodySmall" color="secondary" weight="medium">
        {label(message, inToolStep)}
      </Text>
      {text && <Expandable text={text} code={isData && text !== message.content} limit={isLead ? 300 : undefined} />}
      {message.omitted && (
        <Text color="secondary" italic>
          Not recorded: {message.omitted}
        </Text>
      )}
      {!text && !message.omitted && (
        <Text color="secondary" italic>
          Empty
        </Text>
      )}
      {message.missingParts > 0 && (
        <Failure>{`Incomplete: ${message.missingParts} of its parts could not be found in Loki`}</Failure>
      )}
    </div>
  );
}

const getStyles = (theme: GrafanaTheme2) => ({
  steps: css({ display: 'flex', flexDirection: 'column', gap: theme.spacing(2), listStyle: 'none' }),
  nested: css({ borderLeft: `1px solid ${theme.colors.border.medium}`, paddingLeft: theme.spacing(2) }),
  step: css({ display: 'flex', flexDirection: 'column', gap: theme.spacing(1), minWidth: 0 }),
  selected: css({
    outline: `2px solid ${theme.colors.border.strong}`,
    outlineOffset: theme.spacing(1),
    borderRadius: theme.shape.radius.default,
  }),
  header: css({
    display: 'flex',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    columnGap: theme.spacing(2),
  }),
  name: css({ display: 'flex', alignItems: 'center', gap: theme.spacing(1), minWidth: 0 }),
  subject: css({ overflowWrap: 'anywhere' }),
  message: css({
    display: 'flex',
    flexDirection: 'column',
    gap: theme.spacing(0.5),
    padding: theme.spacing(1.5, 2),
    background: theme.colors.background.secondary,
    borderRadius: theme.shape.radius.default,
    minWidth: 0,
  }),
});
