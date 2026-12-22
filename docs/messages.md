# Keeping messages

Beacon does not keep prompts, replies or tool payloads unless you ask for them:

```sh
BEACON_CAPTURE_CONTENT=true docker compose up
```

`beacon serve` then writes one line per message to Loki. The trace store never gets message text.

## Your SDK has to send them too

| SDK | Switch in your app | What arrives |
|---|---|---|
| OpenAI Agents SDK, LangGraph (OpenInference) | on by default; `OPENINFERENCE_HIDE_INPUTS`/`_OUTPUTS` turn it off | prompts, replies, tool calls and results |
| Grafana agento11y SDKs and plugins | `AGENTO11Y_CONTENT_CAPTURE_MODE=full` | all of the above and the instructions |
| Pydantic AI | on by default; `InstrumentationSettings(include_content=False)` turns it off | all of the above and the instructions |
| Vercel AI SDK | `recordInputs` and `recordOutputs` in its telemetry settings | all of the above |
| Google ADK | `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=SPAN_ONLY` | all of the above and the instructions |
| LiveKit Agents | `allow_pii=True` in its tracing setup | instructions, what the user said, replies |
| Pipecat | always on | instructions, what the user said, replies |
| Claude Agent SDK, Claude Code | `OTEL_LOG_USER_PROMPTS=1`, `OTEL_LOG_TOOL_DETAILS=1`, `OTEL_LOG_TOOL_CONTENT=1` with [beta tracing](https://code.claude.com/docs/en/monitoring-usage) | the user's prompt, each tool's command or file path, and what Read, Bash, Edit and Write returned. **Not the model's replies.** |
| the same, detailed beta tracing | also `ENABLE_BETA_TRACING_DETAILED=1` and `BETA_TRACING_ENDPOINT=http://localhost:4318` | replies, tool arguments and tool results too. Claude Code cuts each text at 60 KB |

Claude Code without beta tracing sends events, not spans. Their text follows the same switch, but it
stays on those log lines, outside the stream described below.

## Where it is and who can read it

```logql
{service_name="beacon-content"} | trace_id="<trace id>"
```

- Anyone who can query that Loki data source can read the messages. Grafana's open-source edition has no
  permissions per data source, so give messages a Loki tenant of their own (`BEACON_LOKI_TENANT`) and
  add it to Grafana only where it may be read.
- Loki in the compose stack has no login. Its port is published on `127.0.0.1` only.
- Error messages and status texts stay on the spans. If your exceptions quote user text, so will the
  trace store.

## How long it stays

[`ops/loki/loki.yaml`](../ops/loki/loki.yaml) keeps this stream for 7 days (`168h`) and everything else
as before. If you run your own Loki, copy its `compactor` and `limits_config` blocks.

## Delete one conversation

```sh
curl -X POST -G http://localhost:3100/loki/api/v1/delete \
  --data-urlencode 'query={service_name="beacon-content"} | conversation_id="<conversation id>"' \
  --data-urlencode "start=$(( $(date +%s) - 604800 ))"
```

Queries stop returning it within 5 minutes. Loki erases it from disk later: after the 10 minutes in
which the request can be taken back, its next compaction and a 2 hour safety delay. An SDK that sends
no conversation id has none to delete by; use `trace_id="<trace id>"` instead. A trace id has 32 digits:
Grafana's lists of traces leave out leading zeros, so put them back first.

Only messages are deleted. The run's spans, tokens and cost stay in Tempo and Prometheus.

## Use your own Loki

| Variable | Default | |
|---|---|---|
| `BEACON_LOKI_URL` | `http://localhost:3100` | |
| `BEACON_LOKI_TENANT` | | sent as `X-Scope-OrgID` |
| `BEACON_LOKI_USERNAME`, `BEACON_LOKI_PASSWORD` | | basic auth |
| `BEACON_SERVE_HOST`, `BEACON_SERVE_PORT` | `127.0.0.1`, `4320` | the service has no login of its own: keep it on a private network |
| `BEACON_SERVE_MAX_BODY_MB` | `16` | larger requests are refused |

On the collector, `BEACON_SERVE_EXPORTER=otlp_http/serve` turns the second branch on and
`BEACON_SERVE_ENDPOINT` says where the service is. `BEACON_CAPTURE_CONTENT` must be `true` on both.
Run one `beacon serve`: it remembers in memory which messages it has written, so two would each write
the history once.
