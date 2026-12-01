# 1. Normalise in the collector, one rule file per SDK

Status: accepted, 2026-12-01

## Context

Each agent SDK emits its own telemetry: Claude Code spans named `claude_code.*` with
`input_tokens`, the Vercel AI SDK's legacy `ai.*` attributes, OpenInference's `llm.*` and
`openinference.span.kind`, and SDKs that already follow the GenAI conventions but with
deviations (`gen_ai.system`, usage on agent spans, `agent_step` operations). Dashboards written
against any one of these break for the others.

The rewrite could happen in the application (a library wrapping each SDK), in the backend
(recording rules, query-time mapping), or in the OpenTelemetry Collector between them.

## Decision

Rewrite in the collector with the `transform` processor (OTTL). Each SDK gets one rule file in
`collector/rules/`, selected by instrumentation scope name, so the files act as a registry of
adapters: adding an SDK is adding a file and a fixture, and no rule can touch another SDK's spans.
Shared rules (deprecated names, agent naming, usage placement, error type) run after the SDK
rules in `common.yaml`; privacy and cost rules run last.

## Consequences

- Applications change nothing but their OTLP endpoint; no Beacon code runs in-process.
- Rules are data, testable with the real collector against recorded fixtures (ADR 5).
- OTTL is limited: no cross-span logic. Claude Code reports tool failures on the
  `claude_code.tool.execution` child, not on the `execute_tool` span, so tool errors are counted
  from both (see `beacon.gen_ai.tool.errors`).
- Normalisation costs collector CPU; the benchmark measures it per span (`make bench`).
