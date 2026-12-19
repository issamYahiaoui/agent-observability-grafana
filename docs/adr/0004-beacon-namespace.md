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
| `beacon.source` | span or event attribute | which rule file normalised it (`claude-agent-sdk`, `claude-code-events`, `vercel-ai`, ...) |
| `beacon.cost.usd` | `chat` spans | cost from the price table in `collector/prices.json`, applied by the generated `collector/rules/cost.yaml` |
| `beacon.cost.usd` | Claude Code `api_request` events | Claude Code's own `cost_usd` (ADR 7) |
| `beacon.voice.framework` | voice spans | `livekit-agents` or `pipecat` |
| `beacon.voice.{stt,eou,llm,tts,turn}.latency` | voice spans | stage latency in seconds |
| `beacon.agent.version_hash` | `chat` and `invoke_agent` spans | hash of the system prompt and tool definitions, for SDKs that send no version |
| `beacon.tape.scope` | any span, set by the agent | which llm-replay-proxy tapes hold the run |
| `beacon.evaluation.model` | `gen_ai.evaluation.result` events | the model that judged |
| `beacon.gen_ai.cost`, `beacon.voice.*.latency`, `beacon.evaluation.score` | metrics | derived in the collector (ADR 3) |

## Consequences

Dashboards use only `gen_ai.*` and these names. When the conventions add an equivalent, the
`beacon.` name is mapped to it and removed in the next minor release.
