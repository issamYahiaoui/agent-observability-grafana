import React from 'react';

import { formatCount, formatDuration, formatShare } from '../domain/format';
import { Failure } from './Failure';

export const ErrorRate = ({ errors, count }: { errors: number; count: number }) =>
  errors > 0 ? <Failure>{`${formatShare(errors, count)} (${formatCount(errors)})`}</Failure> : <>0%</>;

/** Typed on `Stats` fields only, so that the Agents and Tools tables share them. */
export const latencyColumns = [
  {
    id: 'p50' as const,
    header: 'p50 latency',
    sortType: 'number' as const,
    cell: ({ row }: { row: { original: { p50: number } } }) => formatDuration(row.original.p50),
  },
  {
    id: 'p95' as const,
    header: 'p95 latency',
    sortType: 'number' as const,
    cell: ({ row }: { row: { original: { p95: number } } }) => formatDuration(row.original.p95),
  },
];
