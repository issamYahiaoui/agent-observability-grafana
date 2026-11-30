# Spec: agent-observability-grafana

Read `STANDARDS.md` first; it applies to everything here.

## `agent-observability-grafana` — 🔦 Beacon

**Pitch.** One Grafana stack for agents built on any SDK: collector rules that normalise each SDK's telemetry to the OpenTelemetry GenAI conventions, and dashboards built only on those names.

**Why it exists.** Each agent SDK emits different telemetry (`claude_code.*`, legacy token
metrics, `llm.*`), the convention is pre-1.0, and there is no official GenAI dashboard for
self-hosted Grafana. Existing packs are single-SDK or tiny. Instrumentation and eval engines
already exist and are not rebuilt here.

**Stack.** OpenTelemetry Collector config, Grafana dashboards as JSON, `grafana/otel-lgtm`, small Python and TypeScript setup helpers.

**Scope.**
- Collector pipelines that map each SDK's output onto semantic conventions v0.1.0, with a conformance test per SDK: feed recorded telemetry in, assert the normalised names out.
- Dashboards: agent overview (runs, latency, tokens, cost, tool error rate), per-run trace drill-down, eval scores over time by git commit, and voice stage latency for LiveKit Agents and Pipecat.
- One-call setup helpers for FastAPI and NestJS that configure OTLP export and the trace id in logs.
- A replay script that pulls traces from Tempo, scores them with `agent-trajectory-evals`, and writes `gen_ai.evaluation.result` back.
- `docker compose up` gives a stack with sample data so the dashboards are not empty.

**Out of scope.** A new tracer, a new eval engine, a hosted backend, alert routing.

**Acceptance.**
- Conformance tests pass for at least four SDKs, using recorded telemetry fixtures.
- Dashboards load with sample data from a clean clone; screenshots in the README.
- The pinned convention version is stated, with an upgrade note.

**Milestones**
- [ ] M1 Compose stack on `grafana/otel-lgtm`, collector skeleton, sample-data generator, CI
- [ ] M2 Normalisation pipelines and conformance tests for Pydantic AI and Vercel AI SDK
- [ ] M3 Pipelines and tests for Claude Agent SDK, OpenAI Agents SDK, LangGraph
- [ ] M4 Dashboards: overview, drill-down, eval scores, voice stage latency
- [ ] M5 FastAPI and NestJS helpers; Tempo replay script
- [ ] M6 README with screenshots, logo and banner, ADRs
