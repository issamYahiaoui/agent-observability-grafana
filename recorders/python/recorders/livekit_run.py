"""Record one LiveKit Agents voice turn: a real AgentSession with fake STT, LLM and TTS plugins.

No room and no network: the session reads silence from an in-process audio input and plays
into an in-process audio output. The fake STT hears one user utterance, the fake LLM streams
a fixed reply with token usage, and the fake TTS returns silence for it. Every span comes from
livekit-agents' own tracing, exported through `livekit.agents.telemetry.set_tracer_provider`
with PII off.
"""

import asyncio
import sys
import time
from pathlib import Path
from typing import Any

from livekit import rtc
from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    NOT_GIVEN,
    Agent,
    AgentSession,
    APIConnectOptions,
    NotGivenOr,
    utils,
)
from livekit.agents import llm as lk_llm
from livekit.agents import stt as lk_stt
from livekit.agents import tts as lk_tts
from livekit.agents.telemetry import set_tracer_provider
from livekit.agents.voice.io import AudioInput, AudioOutput, AudioOutputCapabilities

from recorders.otlp import recording

USER_TEXT = "When does the museum open tomorrow?"
REPLY_TEXT = "The museum opens at nine tomorrow morning."
SPEECH_S = 1.2  # how long the user talks before the fake STT emits its final transcript
STT_DELAY_S = 0.2
LLM_TTFT_S = 0.3
TTS_TTFB_S = 0.15
REPLY_AUDIO_S = 1.0
SAMPLE_RATE = 16000


class FakeSTT(lk_stt.STT):
    """Streaming STT that hears one utterance and reports its start, transcript and end."""

    def __init__(self) -> None:
        super().__init__(capabilities=lk_stt.STTCapabilities(streaming=True, interim_results=False))
        self.heard = asyncio.Event()

    @property
    def model(self) -> str:
        return "fake-stt"

    @property
    def provider(self) -> str:
        return "fake"

    async def _recognize_impl(
        self, buffer: Any, *, language: Any, conn_options: APIConnectOptions
    ) -> lk_stt.SpeechEvent:
        raise NotImplementedError("the recorder uses streaming recognition only")

    def stream(
        self,
        *,
        language: NotGivenOr[str] = NOT_GIVEN,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
    ) -> "FakeSTTStream":
        return FakeSTTStream(stt=self, conn_options=conn_options)


class FakeSTTStream(lk_stt.RecognizeStream):
    def __init__(self, *, stt: FakeSTT, conn_options: APIConnectOptions) -> None:
        super().__init__(stt=stt, conn_options=conn_options)
        self._fake = stt

    def _send(self, kind: lk_stt.SpeechEventType, text: str = "") -> None:
        alternatives = [lk_stt.SpeechData(text=text, language="en")] if text else []
        self._event_ch.send_nowait(lk_stt.SpeechEvent(type=kind, alternatives=alternatives))

    async def _run(self) -> None:
        if not self._fake.heard.is_set():
            await self._input_ch.recv()  # the clock starts with the first audio frame
            self._send(lk_stt.SpeechEventType.START_OF_SPEECH)
            await asyncio.sleep(SPEECH_S)
            self._send(lk_stt.SpeechEventType.END_OF_SPEECH)
            await asyncio.sleep(STT_DELAY_S)  # the final transcript lands after the user stops
            self._send(lk_stt.SpeechEventType.FINAL_TRANSCRIPT, USER_TEXT)
            self._fake.heard.set()
        async for _ in self._input_ch:
            pass


class FakeLLM(lk_llm.LLM):
    """Streams a fixed reply after a fixed time to first token, then reports token usage."""

    @property
    def model(self) -> str:
        return "gpt-4o-mini"

    @property
    def provider(self) -> str:
        return "fake"

    def chat(
        self,
        *,
        chat_ctx: lk_llm.ChatContext,
        tools: list[lk_llm.Tool] | None = None,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        **_: Any,
    ) -> lk_llm.LLMStream:
        return FakeLLMStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)


class FakeLLMStream(lk_llm.LLMStream):
    async def _run(self) -> None:
        await asyncio.sleep(LLM_TTFT_S)
        for word in REPLY_TEXT.split(" "):
            delta = lk_llm.ChoiceDelta(role="assistant", content=word + " ")
            self._event_ch.send_nowait(lk_llm.ChatChunk(id="fake", delta=delta))
            await asyncio.sleep(0.02)
        usage = lk_llm.CompletionUsage(completion_tokens=11, prompt_tokens=58, total_tokens=69)
        self._event_ch.send_nowait(lk_llm.ChatChunk(id="fake", usage=usage))


class FakeTTS(lk_tts.TTS):
    """Returns silence for each sentence after a fixed time to first byte."""

    def __init__(self) -> None:
        super().__init__(
            capabilities=lk_tts.TTSCapabilities(streaming=False), sample_rate=24000, num_channels=1
        )

    @property
    def model(self) -> str:
        return "fake-tts"

    @property
    def provider(self) -> str:
        return "fake"

    def synthesize(
        self, text: str, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS
    ) -> lk_tts.ChunkedStream:
        return FakeTTSStream(tts=self, input_text=text, conn_options=conn_options)


class FakeTTSStream(lk_tts.ChunkedStream):
    async def _run(self, output_emitter: lk_tts.AudioEmitter) -> None:
        rate = self._tts.sample_rate
        output_emitter.initialize(
            request_id=utils.shortuuid("tts_"), sample_rate=rate, num_channels=1, mime_type="audio/pcm"
        )
        await asyncio.sleep(TTS_TTFB_S)
        chunk = rate // 100  # 10 ms of 16-bit silence per push
        for _ in range(int(REPLY_AUDIO_S * 100)):
            output_emitter.push(b"\x00\x00" * chunk)
            await asyncio.sleep(0)
        output_emitter.flush()


class SilentInput(AudioInput):
    """Feeds silence; the fake STT decides what was said."""

    def __init__(self) -> None:
        super().__init__(label="beacon-silence")
        self._frames = utils.aio.Chan[rtc.AudioFrame]()

    async def __anext__(self) -> rtc.AudioFrame:
        return await self._frames.__anext__()

    def push(self, seconds: float) -> None:
        samples = int(SAMPLE_RATE * seconds)
        self._frames.send_nowait(
            rtc.AudioFrame(
                data=b"\x00\x00" * samples,
                sample_rate=SAMPLE_RATE,
                num_channels=1,
                samples_per_channel=samples,
            )
        )


class ClockOutput(AudioOutput):
    """Plays audio in real time without a device, reporting playback start and end."""

    def __init__(self) -> None:
        super().__init__(
            label="beacon-player", next_in_chain=None, capabilities=AudioOutputCapabilities(pause=False)
        )
        self._pushed = 0.0
        self._started: float | None = None
        self._finish: asyncio.TimerHandle | None = None

    async def capture_frame(self, frame: rtc.AudioFrame) -> None:
        await super().capture_frame(frame)
        self._pushed += frame.duration
        if self._started is None:
            self._started = time.time()
            self.on_playback_started(created_at=self._started)

    def flush(self) -> None:
        super().flush()
        if not self._pushed:
            return
        pushed = self._pushed
        played = time.time() - (self._started or time.time())
        self._finish = asyncio.get_running_loop().call_later(max(pushed - played, 0.0), self._done, pushed)

    def _done(self, pushed: float) -> None:
        self._pushed, self._started, self._finish = 0.0, None, None
        self.on_playback_finished(playback_position=pushed, interrupted=False, synchronized_transcript=None)

    def clear_buffer(self) -> None:
        if self._finish is not None:
            self._finish.cancel()
        if self._pushed:
            self._done(self._pushed)


class Concierge(Agent):
    def __init__(self) -> None:
        super().__init__(instructions="You answer questions about the city museum.")


async def _run_turn() -> None:
    stt = FakeSTT()
    session = AgentSession[None](
        stt=stt,
        llm=FakeLLM(),
        tts=FakeTTS(),
        turn_handling={"turn_detection": "stt", "endpointing": {"min_delay": 0.3, "max_delay": 3.0}},
        aec_warmup_duration=None,
    )
    audio_in = SilentInput()
    session.input.audio = audio_in
    session.output.audio = ClockOutput()
    await session.start(Concierge())
    audio_in.push(0.1)
    await stt.heard.wait()
    await asyncio.sleep(LLM_TTFT_S + TTS_TTFB_S + REPLY_AUDIO_S + 1.5)
    await session.drain()
    await session.aclose()


def main(out: Path) -> None:
    with recording("voice-agent", out) as provider:
        set_tracer_provider(provider, allow_pii=False)
        asyncio.run(_run_turn())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
