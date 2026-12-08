# 4. A small beacon.* namespace for what the conventions do not cover

Status: accepted, 2026-12-01

## Context

v0.1.0 has no attribute for the cost of a call, no names for voice pipeline stages, and no way to
say which SDK produced a span. Inventing `gen_ai.*` names would look official and could collide
with a later release.

## Decision

Use a `beacon.` prefix, documented here, and keep it small:

| Name | Where | Meaning |
|---|---|---|
| `beacon.source` | span attribute | which rule file normalised the span (`claude-agent-sdk`, `vercel-ai`, ...) |
| `beacon.cost.usd` | `chat` spans | cost from the price table in `collector/prices.json`, applied by the generated `collector/rules/cost.yaml` |
| `beacon.voice.framework` | voice spans | `livekit-agents` or `pipecat` |
| `beacon.voice.{stt,eou,llm,tts,turn}.latency` | voice spans | stage latency in seconds |
| `beacon.gen_ai.cost`, `beacon.voice.*.latency`, `beacon.evaluation.score` | metrics | derived in the collector (ADR 3) |

## Consequences

Dashboards use only `gen_ai.*` and these names. When the conventions add an equivalent, the
`beacon.` name is mapped to it and removed in the next minor release.
