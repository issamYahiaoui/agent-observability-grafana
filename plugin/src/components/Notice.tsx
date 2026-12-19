import { Alert } from '@grafana/ui';
import React from 'react';

import { MAX_TRACES, type SearchResult } from '../api';
import { formatCount, plural } from '../domain/format';
import { dateTimeFormat } from '@grafana/data';

export const formatTime = (ms: number) => dateTimeFormat(ms, { format: 'YYYY-MM-DD HH:mm:ss' });

/** Says when a page shows less than what Tempo holds. */
export function SearchNotice({ result: { spans, cut, partialRuns } }: { result: SearchResult }) {
  const oldest = spans.reduce((min, s) => Math.min(min, s.start), Infinity);
  return (
    <>
      {cut && (
        <Alert
          severity="warning"
          title={`Only the newest ${formatCount(MAX_TRACES)} runs are included`}
          bottomSpacing={0}
        >
          Tempo has more runs in this time range. These go back to {formatTime(oldest)}. Choose a shorter time range to
          see the rest.
        </Alert>
      )}
      {partialRuns > 0 && (
        <Alert severity="warning" title="Some totals are too low" bottomSpacing={0}>
          {plural(partialRuns, 'long run')} could only be read in part. Open the conversation to see all of its steps.
        </Alert>
      )}
    </>
  );
}
