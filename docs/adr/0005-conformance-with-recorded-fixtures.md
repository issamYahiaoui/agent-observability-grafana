# 5. Conformance tests: recorded telemetry through the real collector

Status: accepted, 2026-12-01

## Context

The rules are only useful if they produce the convention names for what SDKs really emit, and
SDK output changes between releases. Hand-written input would test our idea of the SDK, not the
SDK. Re-implementing OTTL in Python to test without a collector would test the re-implementation.

## Decision

- Fixtures are recorded from the real SDKs, run against fake models so no key or network is
  needed (`recorders/`): Pydantic AI, OpenAI Agents SDK and LangGraph with OpenInference, the
  Claude Agent SDK runtime (`claude -p`) against a scripted Messages API, and the Vercel AI SDK
  in both its legacy and current OpenTelemetry integrations. LiveKit Agents and Pipecat need a
  live room, so their fixtures are synthesised from the span names in their source, and are
  labelled `synthesised` everywhere they are counted.
- Each test starts the pinned collector image (or `BEACON_OTELCOL_BIN`) with the production
  config plus a file exporter, posts the fixture, and checks the output two ways: the pure
  domain rules in `beacon.domain.conformance`, and a golden snapshot (`expected.json`) of names
  and convention attributes.
- A second test proves the checks have teeth: the raw fixtures of non-native SDKs fail them.

## Consequences

CI needs Docker. Re-recording a fixture after an SDK release is one command plus
`make conformance-update` and a reviewed diff.
