"""Synthesise one voice-agent turn per framework, with the span names and attributes each emits.

Recording LiveKit Agents or Pipecat needs a live room or transport, so these two fixtures are
built with the OpenTelemetry SDK instead, using the names read from the framework source:
livekit-agents 1.9.0 (`livekit/agents/telemetry/trace_types.py`, `voice/agent_activity.py`) and
pipecat-ai 1.17.0 (`pipecat/utils/tracing/service_decorators.py`, `turn_trace_observer.py`).
Times are fixed so the fixture is stable.
"""

import sys
from pathlib import Path

from opentelemetry.trace import SpanKind, Tracer, set_span_in_context

from recorders.otlp import recording

T0 = 1_764_590_400_000_000_000
MS = 1_000_000


def _span(tracer: Tracer, name: str, parent: object, start_ms: int, end_ms: int, attrs: dict[str, object]) -> object:
    ctx = set_span_in_context(parent) if parent is not None else None  # type: ignore[arg-type]
    span = tracer.start_span(name, context=ctx, start_time=T0 + start_ms * MS, kind=SpanKind.INTERNAL,
                             attributes=attrs)  # type: ignore[arg-type]
    span.end(end_time=T0 + end_ms * MS)
    return span


def livekit(out: Path) -> None:
    with recording("voice-agent", out) as provider:
        t = provider.get_tracer("livekit-agents", "1.9.0")
        session = t.start_span("agent_session", start_time=T0)
        ctx = set_span_in_context(session)
        _span(t, "user_turn", session, 0, 1400, {"lk.transcript_confidence": 0.94})
        turn = t.start_span("agent_turn", context=ctx, start_time=T0 + 1400 * MS, attributes={
            "gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "concierge",
            "lk.speech_id": "speech_1", "lk.transcription_delay": 0.21, "lk.end_of_turn_delay": 0.48,
            "lk.e2e_latency": 1.12})
        _span(t, "llm_node", turn, 1400, 2100, {})
        _span(t, "llm_request", turn, 1410, 2090, {
            "gen_ai.operation.name": "chat", "gen_ai.provider.name": "openai",
            "gen_ai.request.model": "gpt-4o-mini", "gen_ai.usage.input_tokens": 410,
            "gen_ai.usage.output_tokens": 38, "lk.response.ttft": 0.36})
        _span(t, "tts_node", turn, 1700, 3900, {})
        _span(t, "tts_request", turn, 1710, 3890, {"lk.tts.label": "cartesia.TTS", "lk.response.ttfb": 0.19})
        turn.end(end_time=T0 + 3900 * MS)
        session.end(end_time=T0 + 4000 * MS)


def pipecat(out: Path) -> None:
    with recording("voice-agent", out) as provider:
        t = provider.get_tracer("pipecat", "1.17.0")
        conv = t.start_span("conversation", start_time=T0, attributes={
            "conversation.id": "conv_1", "conversation.type": "voice"})
        turn = t.start_span("turn", context=set_span_in_context(conv), start_time=T0, attributes={
            "turn.number": 1, "turn.type": "conversation", "turn.user_bot_latency_seconds": 1.05,
            "turn.was_interrupted": False, "turn.duration_seconds": 3.8})
        _span(t, "stt", turn, 0, 1300, {"gen_ai.provider.name": "deepgram", "gen_ai.request.model": "nova-3",
                                        "metrics.ttfb": 0.24, "is_final": True})
        _span(t, "llm", turn, 1350, 2050, {
            "gen_ai.operation.name": "chat", "gen_ai.provider.name": "openai",
            "gen_ai.request.model": "gpt-4o-mini", "gen_ai.usage.input_tokens": 395,
            "gen_ai.usage.output_tokens": 41, "metrics.ttfb": 0.41, "stream": True})
        _span(t, "tts", turn, 1700, 3800, {"gen_ai.provider.name": "cartesia", "gen_ai.request.model": "sonic-2",
                                          "metrics.ttfb": 0.17, "metrics.character_count": 120})
        turn.end(end_time=T0 + 3800 * MS)
        conv.end(end_time=T0 + 4000 * MS)


if __name__ == "__main__":
    {"livekit": livekit, "pipecat": pipecat}[sys.argv[1]](Path(sys.argv[2]))
