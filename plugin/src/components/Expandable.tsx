import { css } from '@emotion/css';
import type { GrafanaTheme2 } from '@grafana/data';
import { Button, useStyles2 } from '@grafana/ui';
import React, { useState } from 'react';

import { formatCount } from '../domain/format';

interface Props {
  text: string;
  /** Characters shown before "Show all". */
  limit?: number;
  code?: boolean;
}

const MAX_LINES = 20;

/** Where to cut: at the limit or after the last line that fits. Undefined when nothing needs hiding. */
export function cutAt(text: string, limit: number): number | undefined {
  const lines = text.split('\n');
  const end = Math.min(limit, lines.slice(0, MAX_LINES).join('\n').length);
  // Hiding a few characters is not worth a button.
  return text.length > end * 1.2 ? end : undefined;
}

/** Recorded text, always shown as text. Long text is shortened, with a button that shows all of it. */
export function Expandable({ text, limit = 1500, code }: Props) {
  const s = useStyles2(getStyles);
  const [open, setOpen] = useState(false);
  const cut = cutAt(text, limit);
  return (
    <div>
      <div className={code ? s.code : s.text} tabIndex={code ? 0 : undefined} role={code ? 'group' : undefined}>
        {cut !== undefined && !open ? `${text.slice(0, cut).trimEnd()}…` : text}
      </div>
      {cut !== undefined && (
        <Button
          className={s.button}
          size="sm"
          fill="text"
          icon={open ? 'angle-up' : 'angle-down'}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? 'Show less' : `Show all ${formatCount(text.length)} characters`}
        </Button>
      )}
    </div>
  );
}

const getStyles = (theme: GrafanaTheme2) => ({
  text: css({ maxWidth: '100ch', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }),
  code: css({
    fontFamily: theme.typography.fontFamilyMonospace,
    fontSize: theme.typography.code.fontSize,
    whiteSpace: 'pre',
    overflowX: 'auto',
  }),
  // Lines the label up with the text above it.
  button: css({ marginTop: theme.spacing(0.5), marginLeft: theme.spacing(-1) }),
});
