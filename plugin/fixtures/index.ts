import type { LokiResponse } from '../src/domain/messages';
import { spansFromSearch, type SearchTrace, type TraceResponse } from '../src/domain/spans';
import lines from './lines.json';
import search from './search.json';
import traces from './traces.json';

export const searchTraces = search.traces as SearchTrace[];
export const searchSpans = searchTraces.flatMap(spansFromSearch);
export const traceResponses = traces as TraceResponse[];
export const lokiResponse = lines as unknown as LokiResponse;
