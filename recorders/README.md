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
| `vercel-ai`, `vercel-ai-otel` | AI SDK 7 `MockLanguageModelV4`, `generateText` with the legacy and current OpenTelemetry integrations | `cd recorders/node && pnpm install && npx tsx src/vercel-ai.ts legacy|modern <out>` |
| `vercel-ai-stream` | AI SDK 7 `MockLanguageModelV4.doStream`, `streamText` with the legacy integration; the mock stream waits 40 ms before its first chunk, so `ai.response.msToFirstChunk` becomes `gen_ai.response.time_to_first_chunk` | `npx tsx src/vercel-ai.ts stream <out>` |
| `livekit-agents`, `pipecat` | Synthesised with the OpenTelemetry SDK from the span and attribute names in the framework source (a live room is needed to record them) | `uv run python -m recorders.voice_synth livekit|pipecat <out>` |

Content capture is off in every recording (`include_content=False`, `recordInputs: false`,
`OPENINFERENCE_HIDE_*`). OpenInference runs need `OPENINFERENCE_HIDE_INPUTS=true
OPENINFERENCE_HIDE_OUTPUTS=true`. The Claude Code recorder strips account, host and session
identifiers before writing.

After re-recording, run `make conformance-update` and review the diff in `expected.json`.
