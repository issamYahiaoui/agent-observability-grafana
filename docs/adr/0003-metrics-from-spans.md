# 3. Derive metrics from normalised spans in the collector

Status: accepted, 2026-12-01

## Context

The overview dashboard needs run counts, latency percentiles, tokens, cost and tool error rate
for every SDK. Few SDKs emit GenAI metrics, the ones that do use different metric names and
versions, and Claude Code's `claude_code.token.usage` counter has its own shape. Computing
everything from traces at query time (TraceQL metrics) depends on Tempo's metrics generator and
is slower for long ranges.

## Decision

Derive metrics from the normalised spans with the `signal_to_metrics` connector, then convert
them to cumulative temporality (`delta_to_cumulative`) for Prometheus. Metric names follow the
conventions where one exists (`gen_ai.client.operation.duration`,
`gen_ai.client.inference.usage.input_tokens`, `gen_ai.execute_tool.duration`,
`gen_ai.invoke_agent.duration`, `gen_ai.client.inference.time_to_first_chunk`) and
`beacon.*` otherwise. Evaluation events become `beacon.evaluation.score`, keyed by
`gen_ai.evaluation.name` and `vcs.ref.head.revision`.

## Consequences

- Every SDK gets identical metrics, including SDKs that emit none.
- Metrics follow the traces: sampling traces before the collector undercounts. Sample after
  Beacon (tail sampling in a second collector) if you need both; `examples/tail-sampling` does
  this and a test checks that the derived counts do not change.
- SDK-native metrics still pass through untouched in the `metrics` pipeline; dashboards ignore them.
