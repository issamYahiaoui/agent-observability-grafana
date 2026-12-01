import random

from beacon.domain.sample import is_tool_span, jitter_tokens, replay_trace
from beacon.domain.spans import StatusCode
from tests.factories import agent, chat, span, tool


def test_replay_gives_new_ids_keeps_structure_and_moves_time() -> None:
    recorded = [agent(), chat(), tool()]
    out = replay_trace(recorded, start_ns=10_000, rng=random.Random(1), speed=2.0)
    root = out[0]
    assert {s.trace_id for s in out} == {root.trace_id} != {recorded[0].trace_id}
    assert all(s.parent_span_id == root.span_id for s in out[1:])
    assert root.parent_span_id == ""
    assert (root.start_ns, root.end_ns) == (10_000, 10_000 + 2_000_000_000)


def test_replay_can_fail_tool_calls() -> None:
    out = replay_trace([agent(), tool()], start_ns=0, rng=random.Random(1), fail_tools=True)
    assert out[1].status is StatusCode.ERROR
    assert out[1].attributes["error.type"] == "ToolError"
    assert out[0].status is StatusCode.UNSET


def test_replay_of_nothing_is_nothing() -> None:
    assert replay_trace([], start_ns=0, rng=random.Random(1)) == []


def test_jitter_keeps_tokens_positive_integers_within_30_percent() -> None:
    (out,) = jitter_tokens([chat(extra={"gen_ai.usage.input_tokens": 100})], random.Random(3))
    value = out.attributes["gen_ai.usage.input_tokens"]
    assert isinstance(value, int)
    assert 70 <= value <= 130


def test_replay_fails_tool_spans_of_every_recorded_shape() -> None:
    raw = [
        span("get_weather", {"openinference.span.kind": "TOOL"}, span_id="1" * 16),
        span("ai.toolCall", {"ai.operationId": "ai.toolCall"}, span_id="2" * 16),
        span("claude_code.tool.execution", {"success": True}, span_id="3" * 16),
    ]
    out = replay_trace(raw, start_ns=0, rng=random.Random(1), fail_tools=True, service_name="demo")
    assert all(s.status is StatusCode.ERROR for s in out)
    assert out[2].attributes["success"] is False
    assert {str(s.resource["service.name"]) for s in out} == {"demo"}
    assert not is_tool_span(span("chat"))
