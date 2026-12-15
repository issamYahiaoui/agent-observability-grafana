# 2. Pin the GenAI semantic conventions to v0.1.0

Status: accepted, 2026-12-01

## Context

The GenAI conventions moved out of `open-telemetry/semantic-conventions` into
`open-telemetry/semantic-conventions-genai`, whose first release is v0.1.0. They are still in
development: v0.1.0 replaced `gen_ai.system` with `gen_ai.provider.name`, renamed the token usage
metric to `gen_ai.client.inference.usage.*`, and added `invoke_workflow` and
`gen_ai.response.time_to_first_chunk`. Targeting "latest" would silently change dashboard names.

## Decision

Pin to `open-telemetry/semantic-conventions-genai` **v0.1.0**. The version is stated in
`src/beacon/domain/conventions.py` (`SEMCONV_VERSION`), printed by `beacon conformance`, and
shown in the README. The conformance checks encode v0.1.0: operation names, span name format,
required attributes, usage only on inference spans, and no deprecated or foreign names.

## Upgrade procedure

1. Run `make drift REF=<new tag>` for the list of names Beacon uses that the release renamed,
   deprecated or removed, then read its changelog for changes in meaning the names do not show.
2. Update `conventions.py` (operations, required attributes, forbidden names) and bump
   `SEMCONV_VERSION`.
3. Update the rule files and `collector/rules/metrics.yaml` for renamed attributes and metrics.
4. Run `make conformance-update`, review the `expected.json` diffs, then `make dashboards`
   if metric names changed, and `make e2e` against a running stack.
5. Record the change in this ADR's history and in the README's conventions section.

## Consequences

Users on SDKs that already emit newer names get them mapped back onto v0.1.0 until Beacon
upgrades. Names outside v0.1.0 that Beacon needs live in `beacon.*` (ADR 4).

A pin can go stale without anyone noticing, so the "Conventions drift" workflow runs
`beacon drift` every Monday against the conventions' `main` branch. It reads the upstream
`model/` YAML, finds the `gen_ai` names that appear in the collector rules, the dashboards and
`conventions.py` (dotted, or as PromQL metric and label names), and lists any that upstream
renamed, deprecated or removed, plus the operation names. The result is in the job summary and
a warning annotation. It never blocks a pull request: upstream `main` is a moving target, and
the decision to upgrade stays a deliberate one.
