"""The Vercel AI SDK streamText fixture pins time to first chunk on every streamed model call."""

from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.otlp_json import parse_traces

NAME = "vercel-ai-stream"


def test_stream_fixture_is_recorded_from_do_stream(fixtures: FixtureDirectory) -> None:
    fixture = next(f for f in fixtures.all() if f.name == NAME)
    streamed = [s for s in parse_traces(fixture.payload) if s.name == "ai.streamText.doStream"]
    assert fixture.meta.method == "recorded"
    assert len(streamed) == 2
    assert all(isinstance(s.attributes.get("ai.response.msToFirstChunk"), float) for s in streamed)


def test_golden_carries_time_to_first_chunk_in_seconds(fixtures: FixtureDirectory) -> None:
    fixture = next(f for f in fixtures.all() if f.name == NAME)
    ms_by_response = {
        s.attributes["ai.response.id"]: s.attributes["ai.response.msToFirstChunk"]
        for s in parse_traces(fixture.payload)
        if s.name == "ai.streamText.doStream"
    }
    assert fixture.expected is not None
    chats = [s["attributes"] for s in fixture.expected if s["attributes"]["gen_ai.operation.name"] == "chat"]
    assert len(chats) == 2
    for attributes in chats:
        ms = ms_by_response[attributes["gen_ai.response.id"]]
        assert isinstance(ms, float)
        assert attributes["gen_ai.response.time_to_first_chunk"] == round(ms / 1000.0, 9)
