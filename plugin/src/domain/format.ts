import type { Cost } from './conversations';

export function formatDuration(ms: number): string {
  if (ms < 1000) {
    return `${Math.round(ms)} ms`;
  }
  if (ms < 59_950) {
    return `${(ms / 1000).toFixed(1)} s`;
  }
  const seconds = Math.round(ms / 1000);
  const [h, m, s] = [Math.floor(seconds / 3600), Math.floor((seconds % 3600) / 60), seconds % 60];
  return h > 0 ? `${h} h ${m} min` : `${m} min ${s} s`;
}

export const formatCount = (n: number) => n.toLocaleString('en-US');

export function formatUsd(usd: number): string {
  if (usd === 0 || usd >= 1) {
    return `$${usd.toFixed(2)}`;
  }
  // Two significant digits, so that a cost of a few micro-dollars does not read as zero.
  const digits = Math.min(10, Math.max(4, 1 - Math.floor(Math.log10(usd))));
  return `$${usd.toFixed(digits)}`;
}

export const formatCost = ({ usd, partial }: Cost) =>
  usd === undefined ? 'Unknown' : `${partial ? 'over ' : ''}${formatUsd(usd)}`;

export const formatShare = (part: number, whole: number) =>
  whole === 0 ? '0%' : `${Number(((part / whole) * 100).toFixed(1))}%`;

/** "1 run", "3 runs". */
export const plural = (n: number, word: string) => `${formatCount(n)} ${word}${n === 1 ? '' : 's'}`;

const OPERATIONS: Record<string, string> = {
  invoke_agent: 'Agent',
  invoke_workflow: 'Workflow',
  execute_tool: 'Tool call',
  chat: 'Model call',
  generate_content: 'Model call',
  text_completion: 'Model call',
  realtime_inference: 'Model call',
};

export function operationName(operation: string): string {
  const words = operation.replaceAll('_', ' ');
  return OPERATIONS[operation] ?? words.charAt(0).toUpperCase() + words.slice(1);
}

/** A failure in words. `_OTHER` is the convention's value for "no specific type". */
export function errorText({ error, errorMessage }: { error?: string; errorMessage?: string }): string {
  const type = error === '_OTHER' ? 'Failed' : `Failed: ${error}`;
  return errorMessage ? `${type} (${errorMessage})` : type;
}
