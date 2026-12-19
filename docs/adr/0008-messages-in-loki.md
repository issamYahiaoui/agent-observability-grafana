# 8. Messages go to Loki through a small service, never to the trace store

Status: accepted, 2026-12-19

## Context

Until v0.11 `BEACON_CAPTURE_CONTENT=true` left prompts, replies and tool payloads on the spans in
Tempo. That is a poor home for them:

- Tempo cuts an attribute at 2 KB by default, so a long prompt was stored in part.
- Every model call repeats the conversation so far, so the same text was stored many times, and a
  long conversation could pass the 5 MB limit on a trace and lose the trace itself.
- Anyone who can open a trace could read the messages, and they lived exactly as long as traces.

Loki takes lines up to 256 KB, has retention per stream and an API to delete by query. But the
collector has no component that turns spans into log lines, and it cannot remember what it already
wrote, which is what storing each message once needs.

## Decision

- The collector normalises first and then splits the spans (`forward` connector). The copy for the
  trace store and the metrics always loses its message text. The copy for `beacon serve` keeps it only
  when `BEACON_CAPTURE_CONTENT=true`.
- `beacon serve` is a small FastAPI service. It takes OTLP/JSON from the collector, reads the messages
  in whatever shape the SDK wrote them, and pushes one line per message to
  `{service_name="beacon-content"}`, with `trace_id`, `span_id`, `conversation_id` and `agent` as
  structured metadata. Text too long for one line is split and joined again by the reader.
- A message's id is a hash of its conversation, role, text and how often the same text came before it
  in that call. A history the next call repeats therefore has ids that were already written, and is
  skipped. Agents that do not send their history say the same short text in a later run under the same
  id; a reply, or the question a call was made for, then gets an id of its own run. What was written is
  remembered in memory only.
- The service answers 200 after Loki accepted the lines, and 503 when Loki is down. The collector then
  keeps the batch in a bounded queue (64 MB) and sends it again. The trace store has its own pipeline
  and never waits for this one.
- The exporter to `beacon serve` is off (`nop`) unless `BEACON_SERVE_EXPORTER=otlp_http/serve` is set,
  as the compose file does. Running the collector image alone works as before.

## Consequences

- **Changed behaviour:** spans in Tempo no longer carry message text, whatever the switch says. Read
  it from Loki by trace id.
- One more container, only needed for messages. Without it every dashboard still works.
- After a restart a message can be written twice under the same id. Readers drop the copy.
- When the queue is full, messages are lost and traces are not.
- The SDK rules no longer delete message text themselves. One file, `collector/rules/privacy.yaml`,
  decides what leaves, and a test runs every recording through it and searches all output for the
  recorded phrases.
