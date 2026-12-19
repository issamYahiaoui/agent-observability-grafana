import { css } from '@emotion/css';
import type { GrafanaTheme2 } from '@grafana/data';
import { InteractiveTable, useStyles2, type Column } from '@grafana/ui';
import React, { type ComponentProps } from 'react';

const PAGE_SIZE = 25;

type Props<T extends object> = Pick<ComponentProps<typeof InteractiveTable<T>>, 'headerTooltips' | 'initialSortBy'> & {
  label: string;
  columns: Array<Column<T>>;
  data: T[];
  getRowId: (row: T) => string;
  /** Number of columns at the start that hold text. The others are numbers, aligned to the right. */
  textColumns: number;
};

export function DataTable<T extends object>({ label, textColumns, ...table }: Props<T>) {
  const className = useStyles2(getStyles, textColumns);
  return (
    <section aria-label={label}>
      <InteractiveTable<T> {...table} className={className} pageSize={PAGE_SIZE} disableSortRemove />
    </section>
  );
}

const getStyles = (theme: GrafanaTheme2, textColumns: number) =>
  css({
    fontVariantNumeric: 'tabular-nums',
    'th, td': { whiteSpace: 'nowrap' },
    [`th:nth-child(n + ${textColumns + 1}), td:nth-child(n + ${textColumns + 1})`]: {
      textAlign: 'right',
      '& > button': { textAlign: 'right', '&:after': { content: 'none' } },
    },
    // The header keeps this room for its sort arrow, so numbers end where their header does.
    [`td:nth-child(n + ${textColumns + 1})`]: { paddingRight: theme.spacing(2.5) },
  });
