# 7. Claude Code without beta tracing: derive metrics from its events

Status: accepted, 2026-12-09

## Context

Claude Code emits spans only with its beta tracing switch on. Most setups turn on its standard
telemetry instead: the `claude_code.token.usage` and `claude_code.cost.usage` counters and, with
a logs exporter, one event per model call (`claude_code.api_request`) and per tool run
(`claude_code.tool_result`). Without a mapping these users see nothing in the overview.

The counters are a poor source for Beacon's metrics:

- They are exported as deltas by default and keyed by `session.id` (plus account and email
  attributes). Dropping those keys merges series from concurrent sessions, which
  `delta_to_cumulative` cannot add up correctly; keeping them gives one series per session.
- Their `input` type excludes cache reads and writes, while the conventions count them in, so
  three series would have to be added together at query time.
- They carry no latency, so the latency panels would stay empty anyway.

Each `api_request` event carries one call's model, input, output, cache read and cache creation
tokens, duration, time to first chunk and cost: what an inference span carries.

## Decision

- `collector/rules/claude-code-events.yaml` maps `api_request` events onto the inference
  attribute names (`gen_ai.operation.name=chat`, `gen_ai.usage.input_tokens` including cache
  reads and writes, output and cache-read tokens, `gen_ai.response.time_to_first_chunk`) and
  `tool_result` events onto `execute_tool` with `error.type` on failure, tagged
  `beacon.source=claude-code-events`.
- The `signal_to_metrics` connector derives the same metrics from those events as from spans
  (ADR 3), with the same attributes, so the dashboards need no new query.
- Cost comes from the event's `cost_usd` (Claude Code's own price, cache writes included) as
  `beacon.cost.usd`, not from the price table, which has no cache-write price.
- Events that carry a trace id are not mapped. Claude Code attaches the active span's trace id
  to its events only when beta tracing is on, and then the spans are already counted.
- The counters pass through unchanged and are not read.

## Consequences

- No double counting whichever mix of traces, metrics and events a user exports.
- A setup that exports only metrics gets no Beacon metrics until it sets `OTEL_LOGS_EXPORTER`.
- Agent runs (`gen_ai.invoke_agent.duration`) need spans; the events have no run boundary.
- The recording in `fixtures/claude-code-events` holds both counters and events, and a test
  checks that the derived token and cost totals equal the counters' totals.
