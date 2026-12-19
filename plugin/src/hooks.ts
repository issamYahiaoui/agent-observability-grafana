import { dateTime, rangeUtil, type DateTime, type TimeRange } from '@grafana/data';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';

import { errorText, type Range } from './api';

export interface Loaded<T> {
  data?: T;
  error?: string;
  loading: boolean;
}

/** Runs `load` when it changes. The last result stays visible while the next one loads. */
export function useLoad<T>(load: () => Promise<T>): Loaded<T> {
  const [state, setState] = useState<Loaded<T> & { of?: () => Promise<T> }>({ loading: true });
  useEffect(() => {
    let current = true;
    load().then(
      (data) => current && setState({ data, loading: false, of: load }),
      (error) => current && setState({ error: errorText(error), loading: false, of: load })
    );
    return () => {
      current = false;
    };
  }, [load]);
  return { data: state.data, error: state.error, loading: state.of !== load };
}

/** Grafana's URL format: "now-6h", or milliseconds since the epoch. */
const parseTime = (text: string) => (/^\d+$/.test(text) ? dateTime(Number(text)) : text);
const printTime = (time: DateTime | string) => (typeof time === 'string' ? time : String(time.valueOf()));

export interface PageRange {
  timeRange: TimeRange;
  range: Range;
  setTimeRange: (range: TimeRange) => void;
  /** Reads relative ranges against the clock again. */
  refresh: () => void;
}

/** The page's time range, kept in the URL so that links and the back button work. */
export function usePageRange(defaultFrom = 'now-6h'): PageRange {
  const [params, setParams] = useSearchParams();
  const [refreshes, setRefreshes] = useState(0);
  const from = params.get('from') || defaultFrom;
  const to = params.get('to') || 'now';
  const timeRange = useMemo(
    () => rangeUtil.convertRawToRange({ from: parseTime(from), to: parseTime(to) }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- a refresh moves "now"
    [from, to, refreshes]
  );
  const range = useMemo(() => ({ from: timeRange.from.valueOf(), to: timeRange.to.valueOf() }), [timeRange]);
  const setTimeRange = useCallback(
    ({ raw }: TimeRange) =>
      setParams((now) => {
        const next = new URLSearchParams(now);
        next.set('from', printTime(raw.from));
        next.set('to', printTime(raw.to));
        return next;
      }),
    [setParams]
  );
  return { timeRange, range, setTimeRange, refresh: useCallback(() => setRefreshes((n) => n + 1), []) };
}
