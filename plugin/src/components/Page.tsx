import { dateTime, type NavModelItem, type TimeRange } from '@grafana/data';
import { PluginPage } from '@grafana/runtime';
import { Alert, Button, LoadingPlaceholder, Stack, TimeRangePicker, ToolbarButton } from '@grafana/ui';
import React, { type ReactNode } from 'react';

import type { Range } from '../api';
import type { Loaded, PageRange } from '../hooks';

interface PageProps<T> {
  nav?: NavModelItem;
  subTitle?: ReactNode;
  pageRange: PageRange;
  loaded: Loaded<T>;
  /** Filters, shown above the content whatever its state. */
  toolbar?: ReactNode;
  children: (data: T) => ReactNode;
}

const absolute = (from: number, to: number): TimeRange => {
  const raw = { from: dateTime(from), to: dateTime(to) };
  return { ...raw, raw };
};

/** Title, time range and refresh, then the content in its loading, error or ready state. */
export function Page<T>({ nav, subTitle, pageRange, loaded, toolbar, children }: PageProps<T>) {
  const { timeRange, range, setTimeRange, refresh } = pageRange;
  const { data, error, loading } = loaded;
  return (
    <PluginPage
      pageNav={nav}
      subTitle={subTitle}
      actions={
        <Stack gap={1} alignItems="center">
          <RangePicker value={timeRange} range={range} onChange={setTimeRange} />
          <ToolbarButton
            icon={loading ? 'spinner' : 'sync'}
            tooltip="Refresh"
            aria-label="Refresh"
            variant="canvas"
            onClick={refresh}
          />
        </Stack>
      }
    >
      <Stack direction="column" gap={2}>
        {toolbar}
        {error !== undefined && (
          <Alert severity="error" title="The data could not be loaded" bottomSpacing={0}>
            <Stack direction="column" gap={1} alignItems="flex-start">
              {error}
              <Button size="sm" variant="secondary" onClick={refresh}>
                Try again
              </Button>
            </Stack>
          </Alert>
        )}
        {error === undefined && data === undefined && <LoadingPlaceholder text="Loading" />}
        {data !== undefined && <div aria-busy={loading}>{children(data)}</div>}
      </Stack>
    </PluginPage>
  );
}

interface RangePickerProps {
  value: TimeRange;
  range: Range;
  onChange: (range: TimeRange) => void;
}

function RangePicker({ value, range: { from, to }, onChange }: RangePickerProps) {
  const span = to - from;
  const move = (by: number) => onChange(absolute(from + by, to + by));
  return (
    <TimeRangePicker
      value={value}
      onChange={onChange}
      onChangeTimeZone={() => {}}
      onMoveBackward={() => move(-span / 2)}
      onMoveForward={() => move(span / 2)}
      onZoom={() => onChange(absolute(from - span / 2, to + span / 2))}
      isOnCanvas
    />
  );
}
