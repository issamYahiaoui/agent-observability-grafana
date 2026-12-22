<p align="center">
  <img src="assets/banner-light.svg#gh-light-mode-only" alt="Beacon: one Grafana stack for agents built on any SDK" width="100%">
  <img src="assets/banner-dark.svg#gh-dark-mode-only" alt="Beacon: one Grafana stack for agents built on any SDK" width="100%">
</p>

# 🔦 Beacon

See what your AI agents said and did, inside the Grafana you already run: every conversation with its tool calls, cost and failures, whatever SDK the agent is built on. Self-hosted, on plain Tempo, Loki and Prometheus.

**[Try it in your browser](https://beacon-agent-observability.mr-issam-yahiaoui.workers.dev/playground/)**: check a recorded agent run, or your own OTLP/JSON trace, against the conventions and see the overview figures computed from it. Nothing to install, no sign-up, no key.

[![CI](https://github.com/issamYahiaoui/agent-observability-grafana/actions/workflows/ci.yml/badge.svg)](https://github.com/issamYahiaoui/agent-observability-grafana/actions/workflows/ci.yml)
![Python 3.12+ · Node 22](https://img.shields.io/badge/python-3.12%2B%20%C2%B7%20node%2022-3776ab)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

<p align="center">
  <a href="docs/walkthrough.mp4"><img src="assets/demo.gif" alt="Beacon in 30 seconds: the conversation list, one conversation where the agent got stuck in a loop, agents by version, and the overview dashboard" width="100%"></a>
  <br><sub>Still image: <a href="assets/demo.png">assets/demo.png</a> · Walkthrough (captioned): <a href="docs/walkthrough.mp4">docs/walkthrough.mp4</a> · Live site: <a href="https://beacon-agent-observability.mr-issam-yahiaoui.workers.dev">beacon-agent-observability.mr-issam-yahiaoui.workers.dev</a></sub>
</p>

## Quickstart

```sh
git clone https://github.com/issamYahiaoui/agent-observability-grafana && cd agent-observability-grafana
docker compose up            # Grafana on :3000, OTLP on :4317 (gRPC) and :4318 (HTTP), sample data flowing
```

Open <http://localhost:3000>: conversations are under *More apps > Beacon*, the dashboards in the *Beacon* folder. Point your own agents at `http://localhost:4318` and they appear beside the sample data. To see message text as well, start it with `BEACON_CAPTURE_CONTENT=true` ([who can read it](docs/messages.md)).

Already running Grafana, Tempo, Loki and Prometheus? [Install the plugin and the collector there](docs/install.md), or use the [Helm chart](docs/kubernetes.md) on Kubernetes.

## The headline number

**13 of 13 SDK fixtures conform** to the GenAI conventions v0.1.0 after the collector rules, all recorded from the real SDKs running against fake models. What the rules cost per span is measured too, in the table below. Reproduce with `make conformance` and `make bench`; both start the pinned collector in Docker.

## By the numbers

<!-- STATS:START -->
| | Value | How it was measured |
|---|---|---|
| SDK fixtures passing conformance | **13 of 13** (all recorded from the real SDKs), GenAI conventions v0.1.0 | `make conformance` |
| Collector overhead per span | **p50 36.19 µs**, p95 46.89 µs (3440 spans per batch, 30 runs after 5 warm-up; Linux x86_64, unknown cpu; commit `30f5a5b`, 2026-12-19) | `make bench`, raw: `bench/results.json` |
| `beacon serve` per span | **p50 81.66 µs**, p95 128.74 µs to read messages, 6.48 µs for the failure rules (344 spans per batch, capture on, Loki not included; same machine) | `make bench` |
| Source lines | Python 5,882, TypeScript 2,780, YAML 719, Shell 118, JSON 74, Dockerfile 20, Markdown 20, SVG 11 | `scc` over src, collector, plugin/src, packages/nestjs/src, ops, scripts |
| Test lines | Python 3,890, TypeScript 520, YAML 188, JavaScript 73 | `scc` over tests, plugin/tests, packages/nestjs/test |
| Tests | 328 Python (90.2% line coverage, 100.4 s) + 3 NestJS (1.2 s) | `pytest --cov`, `vitest run` |
| Runtime dependencies | 3 Python, 10 NestJS helper | direct, from the manifests |
| Images | `beacon` 49.6 MB, `beacon-collector` 115.8 MB | `docker image inspect` after `docker compose build` |
<!-- STATS:END -->

The collector overhead is measured with one batch of every fixture 40 times over. It grows with the batch, because one rule looks values up across the whole batch: that rule takes about half of the time at 3,440 spans and nothing measurable at 86. In use, a batch is one trace.

Every row is produced by `make stats` (`scripts/stats.py`) and refreshed by CI after each release; a CI job fails when the stable rows drift. Raw benchmark samples are in [`bench/results.json`](bench/results.json).

## How it works

```mermaid
flowchart LR
  subgraph apps[Your agents]
    A1[Claude Agent SDK]
    A2[OpenAI Agents SDK<br/>+ OpenInference]
    A3[LangGraph<br/>+ OpenInference]
    A4[Pydantic AI]
    A5[Vercel AI SDK]
    A6[LiveKit Agents / Pipecat]
    A7[Google ADK]
  end
  subgraph col[Beacon collector]
    R[rules per SDK<br/>OTTL transform] --> C[common, cost,<br/>privacy rules]
    C --> M[signal_to_metrics<br/>gen_ai.* metrics]
  end
  apps -- OTLP --> R
  C -- traces, no message text --> T[(Tempo)]
  C -- messages, if you turn it on --> S[beacon serve] --> L
  M -- metrics --> P[(Prometheus)]
  E[eval events<br/>gen_ai.evaluation.result] -- logs --> L[(Loki)]
  E --> M
  T & P & L --> G[Grafana dashboards<br/>GenAI names only]
  RP[beacon replay] -- reads runs --> T
  RP -- scores --> E
```

1. Agents export OTLP to the Beacon collector (`collector/`), a stock `otelcol-contrib` 0.166.0 with Beacon's config.
2. One rule file per SDK that needs one (`collector/rules/*.yaml`) rewrites that SDK's spans onto the conventions: span names `chat {model}`, `execute_tool {tool}`, `invoke_agent {agent}`, `gen_ai.provider.name`, `gen_ai.usage.*` on inference spans only, deprecated and foreign names removed. Then the spans split in two: the trace store gets them without any message text, and `beacon serve` keeps whole messages in Loki, only when `BEACON_CAPTURE_CONTENT=true` ([how to turn it on per SDK, who can read it, how to delete it](docs/messages.md)).
3. The collector derives metrics from the normalised spans and Claude Code's events (`gen_ai.client.operation.duration`, `gen_ai.client.inference.usage.*`, `gen_ai.execute_tool.duration`, `gen_ai.invoke_agent.duration`, cost, voice stage latency, evaluation scores) and sends everything to [`grafana/otel-lgtm`](https://github.com/grafana/docker-otel-lgtm) 0.41.2.
4. Four dashboards in [`ops/grafana/dashboards`](ops/grafana/dashboards), generated by [`ops/grafana/generate.py`](ops/grafana/generate.py), query only `gen_ai_*` and the documented `beacon_*` names.

### Supported SDKs

| SDK | What it emits | Messages | Fixture |
|---|---|---|---|
| Claude Agent SDK (Claude Code runtime 2.1.304) | `claude_code.*` spans with beta tracing | prompts and tools; replies only with detailed beta tracing | recorded with `claude -p` against a scripted Messages API; a second recording (2.1.336) has a failed `Read` call |
| Claude Code 2.1.340 without beta tracing | `claude_code.api_request` and `claude_code.tool_result` events, `claude_code.token.usage` and `claude_code.cost.usage` counters | no | recorded with `claude -p` against the same scripted API, metrics and logs exporters on; the derived totals are checked against the counters |
| OpenAI Agents SDK 0.26.1 | OpenInference `llm.*`, `tool.*` | yes | recorded, scripted Chat Completions transport |
| LangGraph 1.2.24 | OpenInference via LangChain | yes | recorded, scripted Chat Completions transport |
| Pydantic AI 2.77.0 | GenAI spans, with `gen_ai.system` and Logfire extras | yes | recorded with `TestModel` |
| Vercel AI SDK 7 (`LegacyOpenTelemetry`) | `ai.*` spans | yes | recorded with `MockLanguageModelV4` |
| Vercel AI SDK 7 (`@ai-sdk/otel`) | GenAI spans, with `agent_step` and metric names as attributes | yes | recorded with `MockLanguageModelV4` |
| Google ADK 2.16.0 | GenAI spans: `generate_content {model}`, `execute_tool`, `invoke_agent`, `invoke_workflow` | yes | recorded from an `LlmAgent` with a scripted model in place of Gemini; no ADK rule file (see below) |
| Grafana agento11y SDK for Python 0.24.0 | GenAI spans plus `agento11y.*`, with `protocol="otel"` ([how](#grafanas-agento11y-sdks)) | yes | recorded from its `Client` with invented generations |
| Grafana agento11y plugin for Hermes Agent 0.25.0 | the same, one trace per step | yes | recorded by firing the plugin's hooks with one invented turn; Hermes itself was not started |
| LiveKit Agents 1.9.1 | `agent_turn`, `llm_request` with native GenAI attributes, `tts_node`, `lk.*` latencies | yes, without tool calls | recorded from an `AgentSession` with fake STT, LLM and TTS plugins and in-process audio |
| Pipecat 1.18.0 | `turn` and `conversation` (scope `pipecat.turn`), `stt`, `llm`, `tts`, `metrics.ttfb` | yes, without tool calls | recorded from a `PipelineWorker` with fake VAD, STT, LLM and TTS services and a null transport |

*Messages* says whether the SDK sends prompts, replies and tool payloads that the [conversation page](#conversations) can show once you [turn capture on](docs/messages.md).

Recorders live in [`recorders/`](recorders/README.md); each fixture's `fixture.json` names its package version and method.

### SDKs that already emit GenAI spans

An SDK whose spans already follow the conventions needs no rule file of its own. Google ADK 2.x is one: the common rules drop the tool definitions it records by default, and its spans are labelled with their tracer name, so it appears as `gcp.vertex.agent` in the overview's SDK filter. Any other SDK with native GenAI output is labelled the same way. Inference spans count whether the SDK names them `chat`, `generate_content` or `text_completion`. Gemini models are not in `collector/prices.json`, so ADK runs carry no cost until you add your prices there and run `make prices`.

### Grafana's agento11y SDKs

The SDKs and coding-agent plugins of [grafana/agento11y](https://github.com/grafana/agento11y), made for Grafana Cloud, can send to Beacon instead. Switch the SDK to its OpenTelemetry mode, which it still calls experimental (checked with 0.24.0 on 2026-12-19), and point OTLP at the collector:

```bash
export AGENTO11Y_PROTOCOL=otel AGENTO11Y_ENABLE_EXPERIMENTAL_FEATURES=true
export AGENTO11Y_CONTENT_CAPTURE_MODE=full   # the plugins send no message text without it
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
```

The Python SDK needs the extra `agento11y[otel]` and sends through your app's OpenTelemetry tracer provider. The Hermes plugin sets up its own, and stays off until `AGENTO11Y_AUTH_TOKEN` is set: any value does, since nothing is uploaded. You need no Grafana Cloud account. Two things differ from their own upload. Guards, scores and experiments go to their API and do not arrive over OTLP. And these spans have no agent run around them: the Conversations page works, the dashboards' run panels stay empty, and where each step is its own trace, as with Hermes, every step counts as a run and a loop across steps is not found.

Can't switch the mode? `beacon serve` also takes the SDKs' normal HTTP upload. It is off until you set a token of your own, on `beacon serve` and in the SDK:

```sh
BEACON_AGENTO11Y_TOKEN=<token> docker compose up

export AGENTO11Y_PROTOCOL=http AGENTO11Y_ENDPOINT=http://localhost:4320
export AGENTO11Y_AUTH_MODE=bearer AGENTO11Y_AUTH_TOKEN=<token>
```

To take uploads from other machines, put a reverse proxy with TLS in front and pass on only `/api/v1/generations:export`. The token protects that path alone: `/v1/traces` on the same port is for the collector and has no login.

An upload holds the model calls with their messages, and no tool timings, so prefer the OpenTelemetry mode where you can. Choose one of the two: with both, every call is counted twice. A repeated upload is counted once, unless `beacon serve` was restarted in between. [upload.py](examples/agento11y-upload/upload.py) sends a whole conversation this way.

### Claude Code without beta tracing

Most Claude Code setups export metrics and events, not spans:

```bash
export CLAUDE_CODE_ENABLE_TELEMETRY=1
export OTEL_METRICS_EXPORTER=otlp OTEL_LOGS_EXPORTER=otlp
export OTEL_EXPORTER_OTLP_PROTOCOL=http/json OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
```

The collector maps each `claude_code.api_request` event onto the inference names (`gen_ai.usage.input_tokens` with cache reads and writes included, output and cache-read tokens, time to first chunk, Claude Code's own cost) and each `claude_code.tool_result` event onto `execute_tool`, then derives the same `gen_ai.client.inference.usage.*`, `gen_ai.client.operation.duration`, `gen_ai.execute_tool.duration` and cost metrics as for spans, under `beacon.source="claude-code-events"`. The overview's token, cost, latency and tool panels fill without a Claude Code specific query. Agent runs need spans, so the runs panels stay empty for this source.

The logs exporter is what matters: the `claude_code.token.usage` and `claude_code.cost.usage` counters pass through unchanged and are not read, because they count the same calls as the events. Events that carry a trace id (beta tracing on) are left alone, since their spans are already counted. See [ADR 7](docs/adr/0007-claude-code-events.md).

### Dashboards

| Agent overview | Run drill-down |
|---|---|
| ![Agent overview: runs, p95 duration, tokens, cost, tool error rate, cache hit share, and per-model charts](assets/screenshots/agent-overview-light.png#gh-light-mode-only)![Agent overview: runs, p95 duration, tokens, cost, tool error rate, cache hit share, and per-model charts](assets/screenshots/agent-overview-dark.png#gh-dark-mode-only) | ![Run drill-down: list of agent runs and one run's span tree](assets/screenshots/run-drilldown-light.png#gh-light-mode-only)![Run drill-down: list of agent runs and one run's span tree](assets/screenshots/run-drilldown-dark.png#gh-dark-mode-only) |
| **Evaluation scores by commit** | **Voice stage latency** |
| ![Evaluation scores: mean score per git commit over time](assets/screenshots/eval-scores-light.png#gh-light-mode-only)![Evaluation scores: mean score per git commit over time](assets/screenshots/eval-scores-dark.png#gh-dark-mode-only) | ![Voice latency: STT, end of turn, LLM and TTS per framework](assets/screenshots/voice-latency-light.png#gh-light-mode-only)![Voice latency: STT, end of turn, LLM and TTS per framework](assets/screenshots/voice-latency-dark.png#gh-dark-mode-only) |

The screenshots follow your GitHub theme. `make demo` captures each dashboard in Grafana's dark and light themes (`&theme=` in the URL) into `assets/screenshots/`, and the release job regenerates them.

From any span in the drill-down, **Logs for this span** opens the run's logs in Loki: every line with that trace id, from every service, so the agent's own logs and the evaluator's scores show together. The window runs from 5 minutes before the span to 1 hour after it, to catch scores written after the run. The setting lives in [`ops/grafana/datasources.yaml`](ops/grafana/datasources.yaml), which replaces the datasources file in `grafana/otel-lgtm`; copy its `tracesToLogsV2` block into your own Tempo datasource to get the same link.

### Conversations

| One conversation | Conversations |
|---|---|
| ![One conversation: a warning that the agent called the same tool five times, then the system prompt, the question and each tool call](assets/screenshots/conversation-light.png#gh-light-mode-only)![One conversation: a warning that the agent called the same tool five times, then the system prompt, the question and each tool call](assets/screenshots/conversation-dark.png#gh-dark-mode-only) | ![Conversation list: start, agent, runs, duration, tokens, cost, errors and findings](assets/screenshots/conversations-light.png#gh-light-mode-only)![Conversation list: start, agent, runs, duration, tokens, cost, errors and findings](assets/screenshots/conversations-dark.png#gh-dark-mode-only) |
| **Agents by version** | **Tools** |
| ![Agents by version: runs, error rate, cost and latency, with one row per version](assets/screenshots/agents-light.png#gh-light-mode-only)![Agents by version: runs, error rate, cost and latency, with one row per version](assets/screenshots/agents-dark.png#gh-dark-mode-only) | ![Tools: calls, error rate, latency, and the latest failures](assets/screenshots/tools-light.png#gh-light-mode-only)![Tools: calls, error rate, latency, and the latest failures](assets/screenshots/tools-dark.png#gh-dark-mode-only) |

Dashboards show totals. The Beacon app for Grafana, built in [`plugin/`](plugin/src/README.md) and loaded by the compose stack under *More apps > Beacon*, shows the single conversation:

- **Conversations**: find one by agent, model, SDK, service, error or finding.
- **One conversation**: messages, tool calls with their arguments and results, model calls and sub-agents in order, each with its tokens, cost and latency. Without `BEACON_CAPTURE_CONTENT=true` it shows the steps and not the text.
- **Agents** and **Tools**: runs, error rate, cost and latency per agent version and per tool. The version is `gen_ai.agent.version` if your SDK sends it, else a hash of the system prompt and tool definitions. Put a date or a user's name in the system prompt and every run becomes a new version: send `gen_ai.agent.version` then.

It has no backend and no storage: it queries your Tempo, Loki and Prometheus data sources with the rights of whoever is looking.

### Why a run went wrong

`beacon serve` checks every finished run for loops, repeated tool failures, missing answers, and runs over your cost, step or context limits, and keeps what it finds in Loki. `beacon export-test <trace id>` turns such a run into a pytest test that fails until the agent is fixed, with common secrets masked. Three Grafana alert rules, for failures, cost per run and loops, link to the conversations behind them. All of it is described in [docs/findings.md](docs/findings.md).

Rules cannot tell whether an answer was any good. For that, `beacon serve` can ask a model of your own about a sample of finished runs, inside a daily token budget. It is off by default, and sends those messages to the model you name: [docs/scoring.md](docs/scoring.md).

### Playground

The [playground](https://beacon-agent-observability.mr-issam-yahiaoui.workers.dev/playground/) runs Beacon's own Python (`src/beacon/playground.py` and the domain code the conformance tests use) in [Pyodide](https://pyodide.org), served from the site itself, in a web worker. Paste an OTLP/JSON trace export and it reports every convention violation, what went wrong in the run by the same rules as `beacon serve`, the overview panel figures (runs, duration, tokens, cost, tool error rate, cache hit share, time to first chunk) and the trajectory an evaluator would read. The example runs are recorded fixtures with the collector's golden output applied, labelled as recorded: the collector and Grafana do not run in a browser. Nothing you paste is sent anywhere or stored. `make site-test` drives it in Chromium; see [ADR 6](docs/adr/0006-playground-in-pyodide.md).

### Setup helpers and evaluation replay

- **FastAPI**: `from beacon.integrations.fastapi import setup_telemetry; setup_telemetry(app)` (extra `beacon-otel[fastapi]`). JSON logs with `trace_id` always; OTLP traces and logs when `BEACON_TELEMETRY_ENABLED=true`.
- **NestJS**: `const { app } = await createTracedApp(AppModule)` from [`packages/nestjs`](packages/nestjs/README.md). Same behaviour, config validated with Zod.
- **Replay**: `beacon replay --since 3600` finds `invoke_agent` runs in Tempo, rebuilds each as a C1 trajectory, scores it, and writes `gen_ai.evaluation.result` events tagged with `BEACON_GIT_COMMIT`. It prints which scorer it picked:
  - With [`agent-trajectory-evals`](https://github.com/issamYahiaoui/agent-trajectory-evals) installed in the same environment (`uv sync --extra trail` in a clone, or `pip install "trajassert @ git+https://github.com/issamYahiaoui/agent-trajectory-evals@v0.12.0"`), each run goes through its checks: `max_steps` always (`BEACON_TRAIL_MAX_STEPS`, 20), and `cost_under`, `tokens_under` and `step_duration_under` when `BEACON_TRAIL_COST_UNDER_USD`, `BEACON_TRAIL_INPUT_TOKENS_UNDER` / `BEACON_TRAIL_OUTPUT_TOKENS_UNDER` or `BEACON_TRAIL_STEP_MS_UNDER` set a budget. Each check becomes a `trail.<check>` score of 1 or 0 with its message as the explanation, and `trail.score` is the share that passed. Checks about which tools a task should call need the task, so they stay in that task's own tests.
  - Without it, a built-in rule scorer reports `task_completed` and `tool_success_rate` from the trace alone.
  - `BEACON_SCORER` overrides the choice: `auto` (default), `trail`, `rule`, or a `module:function` that takes a C1 dict and returns `[{name, score, label?, explanation?}]`.

## Conventions version

Beacon targets [`open-telemetry/semantic-conventions-genai`](https://github.com/open-telemetry/semantic-conventions-genai) **v0.1.0**, which is still in development. Upgrading is a procedure, not a find-and-replace: see [ADR 2](docs/adr/0002-pin-genai-conventions-v0.1.0.md) for the steps (update `conventions.py`, the rules and metric names, then `make conformance-update` and review the diffs). A weekly, non-blocking workflow runs `make drift` against the conventions' `main` branch and lists, in its job summary, every name Beacon uses that upstream has renamed, deprecated or removed since the pin. Names the conventions do not cover yet, such as cost and voice stages, live under `beacon.*` ([ADR 4](docs/adr/0004-beacon-namespace.md)).

## Design decisions and tradeoffs

- **Normalise in the collector, not in your process** ([ADR 1](docs/adr/0001-normalise-in-the-collector.md)). Nothing to install in the app; the cost is that OTTL sees one span at a time. Claude Code reports a failed tool on a child span, so the collector holds each trace for `BEACON_TRACE_WAIT` (2 s) to lift the error onto its `execute_tool` span.
- **Messages live in Loki, not on spans** ([ADR 8](docs/adr/0008-messages-in-loki.md)). Tempo cuts attributes at 2 KB and every model call repeats the history. `beacon serve` writes each message once, whole, with its own retention. The cost is one more container, needed only for messages.
- **Metrics come from traces** ([ADR 3](docs/adr/0003-metrics-from-spans.md)). Every SDK gets the same metrics, including those that emit none. If you sample traces before Beacon, the metrics are sampled too. To store fewer traces, sample after Beacon: [`examples/tail-sampling`](examples/tail-sampling/README.md) chains a tail-sampling collector behind it that keeps failed and slow runs and a share of the rest, while the metrics still count every run.
- **Claude Code's events, not its counters** ([ADR 7](docs/adr/0007-claude-code-events.md)). Without beta tracing, each `api_request` event carries one call's tokens, latency and cost, so it feeds the same per-call metrics as a span. The `claude_code.token.usage` counter is keyed by session and exported as deltas; merging it would need per-session state in the collector. The cost is that a setup exporting only metrics shows nothing in the overview until `OTEL_LOGS_EXPORTER=otlp` is set.
- **Conformance runs the real collector on recorded telemetry** ([ADR 5](docs/adr/0005-conformance-with-recorded-fixtures.md)). Slower than unit tests on a re-implementation, and it needs Docker, but it tests what actually ships.
- **Cost is a price table in the collector.** It is easy to audit and wrong the day a price changes. The table is data in `collector/prices.json` (USD per million tokens for input, cached input and output, by model prefix, first match wins); edit it for your contract and run `make prices` to regenerate the OTTL rule in `collector/rules/cost.yaml`. CI fails if the two differ, and a test checks the cost on every fixture's inference spans against the table.

## Compared with

Checked against each project's own pages on 2026-12-19.

- **[Grafana Cloud Agent Observability](https://grafana.com/docs/grafana-cloud/observe-and-act/agent-observability/)** shows conversations, agent versions, online evaluation, guards and experiments, and [runs in Grafana Cloud](https://grafana.com/compare/grafana-vs-langsmith/), [billed by usage](https://grafana.com/docs/grafana-cloud/observe-and-act/agent-observability/pricing/). Choose it if you want those features run for you. Beacon is the self-hosted part: conversations, versions and failure findings on a Grafana you run, with no guards and no experiments. It accepts [the same SDKs](#grafanas-agento11y-sdks), so trying one does not rule out the other.
- **[Langfuse](https://github.com/langfuse/langfuse#readme)** and **[Arize Phoenix](https://github.com/Arize-ai/phoenix#readme)** are open-source platforms of their own, with evaluation, human annotation and prompt tools. Choose one if that is your daily work. Beacon adds no second place to look: agents sit beside your other metrics, logs and traces, under the same alerts and logins.
- **[OpenLIT](https://github.com/openlit/openlit#readme)** instruments SDKs and brings its own dashboard, evaluations and prompt management. Choose it if you want instrumentation and UI from one project. Beacon does not instrument anything: it reads what your SDKs already send.
- **[OpenLLMetry](https://github.com/traceloop/openllmetry#readme)** and **[OpenInference](https://github.com/Arize-ai/openinference#readme)** are instrumentation, not a place to look. Beacon works with OpenInference for the OpenAI Agents SDK and LangGraph.

## When not to use this

- You use one SDK and its vendor's tool already shows what you need.
- You need prompt management, datasets or human annotation. Beacon has none of them.
- You must limit who reads prompts inside one Grafana. The open-source edition has no permissions per data source: everyone who can query that Loki can read captured messages. Keep capture off, or give messages a Loki and a Grafana of their own ([details](docs/messages.md#where-it-is-and-who-can-read-it)).
- You need production storage from the compose file: `grafana/otel-lgtm` is for development and demos. [Connect your own](docs/install.md) instead.
- You cannot allow an unsigned plugin. The app is not signed or in Grafana's catalog yet, so it needs a Grafana whose configuration you control; the collector and the dashboards work without it.
- You cannot run a collector between your apps and your backend.

## Contributing

Bug reports and ideas are welcome in [issues](https://github.com/issamYahiaoui/agent-observability-grafana/issues). Changes per release are in [`CHANGELOG.md`](CHANGELOG.md).

## License

[MIT](LICENSE)

<!-- SERIES:START -->
## Part of a series

Small, measured pieces of the agent stack. Each works alone and plugs into the next.

| | Repo | What it is |
|---|---|---|
| 📼 Tape | [`llm-replay-proxy`](https://github.com/issamYahiaoui/llm-replay-proxy) | Record real LLM API traffic once, replay it byte for byte in tests, in any language. |
| 🧰 Once | [`tool-once`](https://github.com/issamYahiaoui/tool-once) | Define an agent tool once in TypeScript; use it in every SDK and over MCP. |
| 🤺 Shootout | [`agent-harness-shootout`](https://github.com/issamYahiaoui/agent-harness-shootout) | The same ten agent tasks run through five harnesses, with trajectories, tokens, latency and success side by side. |
| 👣 Trail | [`agent-trajectory-evals`](https://github.com/issamYahiaoui/agent-trajectory-evals) | pytest assertions for what an agent did, not just what it said, with the score change posted on every pull request. |
| 📒 Ledger | [`agent-memory-ledger`](https://github.com/issamYahiaoui/agent-memory-ledger) | A memory service for agents where every write records why it happened and every recall shows its score. |
| 🎧 Callsift | [`callsift`](https://github.com/issamYahiaoui/callsift) | Classify call recordings into a strict QA schema using several engines fused by deterministic rules, with reproducible evals. |
| 🚧 Gatekeeper | [`rag-pr-gate`](https://github.com/issamYahiaoui/rag-pr-gate) | A RAG service where no retrieval change merges without its effect on recall and citation correctness showing up on the pull request. |
| ✍️ Countersign | [`agent-tool-confirm`](https://github.com/issamYahiaoui/agent-tool-confirm) | Human approval for destructive agent tool calls, as a small library: the model cannot change the arguments between preview and execution. |
| ⏱️ Stopwatch | [`voice-latency-bench`](https://github.com/issamYahiaoui/voice-latency-bench) | How much latency does your voice agent framework add, and how do Arabic and English compare? |
| 📞 Caller | [`voice-agent-evals`](https://github.com/issamYahiaoui/voice-agent-evals) | Regression tests for voice agents with pre-recorded callers, so the same call is placed the same way every time. |
| **🔦 Beacon** | [`agent-observability-grafana`](https://github.com/issamYahiaoui/agent-observability-grafana) | One Grafana stack for agents built on any SDK: collector rules that normalise each SDK's telemetry to the OpenTelemetry GenAI conventions, and dashboards built only on those names. |
| ✂️ Tailor | [`llm-context-fit`](https://github.com/issamYahiaoui/llm-context-fit) | Fit a conversation into a token budget without breaking it: tool results are cut by whole records, stay valid JSON, and say how much was removed. |
| 🧹 Thrift | [`prompt-cache-lint`](https://github.com/issamYahiaoui/prompt-cache-lint) | Find what breaks your prompt cache, offline, in CI, and put a price on it. |
| ⚖️ Verdict | [`llm-decide`](https://github.com/issamYahiaoui/llm-decide) | Ask a model a typed question and get probabilities, not prose. |
| 🚪 Open Door | [`ai-crawl-readiness`](https://github.com/issamYahiaoui/ai-crawl-readiness) | Can AI crawlers and answer engines actually read your site? One binary, one score, with evidence. |
| 🧱 Stack | [`agent-stack`](https://github.com/issamYahiaoui/agent-stack) | The whole series running together from one compose file. |
<!-- SERIES:END -->
