# Recorders

Scripts that produce the telemetry fixtures in `fixtures/`. Each runs a real SDK against a fake
model (no API key, no network) and writes what the SDK exports as OTLP/JSON.

| Fixture | How | Command |
|---|---|---|
| `pydantic-ai` | Pydantic AI `TestModel` | `cd recorders/python && uv run python -m recorders.pydantic_ai_run ../../fixtures/pydantic-ai/input.json` |
| `openai-agents` | OpenAI Agents SDK + OpenInference, scripted Chat Completions transport | `uv run python -m recorders.openai_agents_run …` |
| `langgraph` | LangGraph + OpenInference, scripted Chat Completions transport | `uv run python -m recorders.langgraph_run …` |
| `claude-agent-sdk` | `claude -p` (the Agent SDK runtime) against a scripted Messages API, beta tracing on | `uv run python -m recorders.claude_code_run …` |
| `claude-agent-sdk-tool-error` | The same run, but the scripted model asks to read a file that does not exist, so the tool fails | `uv run python -m recorders.claude_code_run … --fail-tool` |
| `claude-code-events` | The same run with beta tracing off and the metrics and logs exporters on; writes `metrics.json` and `logs.json` into the fixture folder. `expected.json` holds the metrics the collector derives from the events (`tests/integration/test_claude_code_events.py`) | `uv run python -m recorders.claude_code_run ../../fixtures/claude-code-events --metrics` |
| `vercel-ai`, `vercel-ai-otel` | AI SDK 7 `MockLanguageModelV4`, `generateText` with the legacy and current OpenTelemetry integrations | `cd recorders/node && pnpm install && npx tsx src/vercel-ai.ts legacy|modern <out>` |
| `vercel-ai-stream` | AI SDK 7 `MockLanguageModelV4.doStream`, `streamText` with the legacy integration; the mock stream waits 40 ms before its first chunk, so `ai.response.msToFirstChunk` becomes `gen_ai.response.time_to_first_chunk` | `npx tsx src/vercel-ai.ts stream <out>` |
| `google-adk` | Google ADK `LlmAgent` run by `InMemoryRunner`, a scripted `BaseLlm` in place of Gemini that asks for one tool, then answers; ADK's default (semconv-aligned) telemetry schema | `uv run python -m recorders.google_adk_run ../../fixtures/google-adk/input.json` |
| `agento11y` | Grafana's agento11y SDK, `Client` with `protocol="otel"`: two generations and a tool call, recorded inside an app span | `uv run python -m recorders.agento11y_run ../../fixtures/agento11y/input.json` |
| `agento11y-hermes` | Grafana's real Hermes plugin; the script fires its hooks for one invented turn, with the arguments Hermes passes. Hermes is not started. The plugin warns that it cannot flush a tracer provider it did not create; the recorder flushes it | `uv run python -m recorders.agento11y_hermes_run ../../fixtures/agento11y-hermes/input.json` |
| `livekit-agents` | LiveKit Agents `AgentSession` with fake STT, LLM and TTS plugins, no room: silence in through an in-process audio input, the reply played into an in-process output. The fake STT hears one utterance, the LLM streams a fixed reply with token usage | `uv run python -m recorders.livekit_run ../../fixtures/livekit-agents/input.json` |
| `pipecat` | Pipecat `PipelineWorker` with tracing on, fake VAD, segmented STT, LLM and TTS services, and a null transport that feeds 1.2 s of tone, then silence, in real time | `uv run python -m recorders.pipecat_run ../../fixtures/pipecat/input.json` |

Content capture is on in every recording, so the tests can follow a message from the SDK to Loki and
prove that it stops at the collector when capture is off. The text is invented: a weather question,
a museum, a note that says "ship on Friday". Never record real conversations.
`claude-agent-sdk-tool-error` is the exception: it keeps a newer CLI's default output, without content.
The Claude Code recorder strips account, host and session identifiers, and Claude Code's own system
text, before writing.

The voice recorders run in real time (a few seconds each), so their latencies differ slightly
between recordings. After re-recording, run `make conformance-update` and review the diff in
`expected.json` (spans) and `messages.json` (messages, capture on).
