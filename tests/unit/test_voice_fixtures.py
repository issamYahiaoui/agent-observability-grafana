"""The LiveKit Agents and Pipecat fixtures are recordings of one full voice turn each."""

import pytest

from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.otlp_json import parse_traces

#: Span names each framework exports for one turn: the stage spans the voice rules read.
TURN_SPANS = {
    "livekit-agents": {"user_turn", "agent_turn", "llm_node", "llm_request", "tts_node", "tts_request"},
    "pipecat": {"conversation", "turn", "stt", "llm", "tts"},
}
STAGES = ("stt", "eou", "llm", "tts", "turn")


def test_every_fixture_is_recorded_from_its_sdk(fixtures: FixtureDirectory) -> None:
    assert {f.name: f.meta.method for f in fixtures.all() if f.meta.method != "recorded"} == {}


@pytest.mark.parametrize("name", sorted(TURN_SPANS))
def test_voice_recording_holds_one_whole_turn(name: str, fixtures: FixtureDirectory) -> None:
    fixture = next(f for f in fixtures.all() if f.name == name)
    names = [s.name for s in parse_traces(fixture.payload)]
    assert TURN_SPANS[name] <= set(names)
    turn = "agent_turn" if name == "livekit-agents" else "turn"
    assert names.count(turn) == 1


@pytest.mark.parametrize(
    ("name", "stages"),
    [("livekit-agents", STAGES), ("pipecat", ("stt", "llm", "tts", "turn"))],
)
def test_golden_has_each_stage_latency_once(
    name: str, stages: tuple[str, ...], fixtures: FixtureDirectory
) -> None:
    fixture = next(f for f in fixtures.all() if f.name == name)
    assert fixture.expected is not None
    for stage in stages:
        values = [
            s["attributes"][f"beacon.voice.{stage}.latency"]
            for s in fixture.expected
            if f"beacon.voice.{stage}.latency" in s["attributes"]
        ]
        assert len(values) == 1, stage
        assert 0 < values[0] < 5


def test_livekit_llm_latency_is_the_native_time_to_first_chunk(fixtures: FixtureDirectory) -> None:
    fixture = next(f for f in fixtures.all() if f.name == "livekit-agents")
    assert fixture.expected is not None
    (chat,) = [
        s["attributes"] for s in fixture.expected if s["attributes"].get("gen_ai.operation.name") == "chat"
    ]
    assert chat["beacon.voice.llm.latency"] == chat["gen_ai.response.time_to_first_chunk"]
