import { css } from '@emotion/css';
import type { GrafanaTheme2 } from '@grafana/data';
import { Icon, useStyles2 } from '@grafana/ui';
import React from 'react';

/** A failed state: an icon and words, so that it does not depend on colour. */
export function Failure({ children }: { children: string }) {
  const className = useStyles2(getStyles);
  return (
    <span className={className}>
      <Icon name="exclamation-circle" aria-hidden /> {children}
    </span>
  );
}

const getStyles = (theme: GrafanaTheme2) =>
  css({ color: theme.colors.error.text, overflowWrap: 'anywhere', svg: { verticalAlign: 'text-bottom' } });
