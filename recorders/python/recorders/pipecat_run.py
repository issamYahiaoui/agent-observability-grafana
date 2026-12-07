"""Record one Pipecat voice turn: a real PipelineWorker with fake VAD, STT, LLM and TTS services.

No network and no audio device: a null transport feeds 20 ms audio frames in real time and
drops what the bot says. The fake VAD hears speech for the first SPEECH_S seconds, the fake
segmented STT transcribes that segment, the fake LLM streams a fixed reply with token usage,
and the fake TTS returns silence for it. Every span comes from Pipecat's own tracing
(`enable_tracing=True`), through the global tracer provider as Pipecat expects.
"""

import asyncio
import sys
from collections.abc import AsyncGenerator
from pathlib import Path

from opentelemetry import trace
from pipecat.audio.vad.vad_analyzer import VADAnalyzer, VADParams
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    OutputAudioRawFrame,
    StartFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.metrics.metrics import LLMTokenUsage
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.llm_service import LLMService
from pipecat.services.settings import LLMSettings, STTSettings, TTSSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.services.tts_service import TTSService
from pipecat.transports.base_input import BaseInputTransport
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import TransportParams
from pipecat.turns.user_start.vad_user_turn_start_strategy import VADUserTurnStartStrategy
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import (
    SpeechTimeoutUserTurnStopStrategy,
)
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.utils.time import time_now_iso8601
from pipecat.utils.tracing.service_decorators import traced_llm, traced_stt, traced_tts
from pipecat.workers.runner import WorkerRunner

from recorders.otlp import recording

USER_TEXT = "When does the museum open tomorrow?"
REPLY_TEXT = "The museum opens at nine tomorrow morning."
SAMPLE_RATE = 16000
FRAME_S = 0.02
SPEECH_S = 1.2  # the fake VAD hears speech for this long, then silence
STT_DELAY_S = 0.2
LLM_TTFT_S = 0.3
TTS_TTFB_S = 0.15
REPLY_AUDIO_S = 1.0
RUN_S = 8.0  # how long the conversation lasts; the turn closes a few seconds after the reply
# A square wave stands in for the user's voice: the VAD also checks volume, so silence never
# counts as speech, whatever the analyser says.
TONE = (b"\xff\x3f" * 20 + b"\x01\xc0" * 20) * 8


class ScriptedVAD(VADAnalyzer):
    """Reports speech for the first SPEECH_S seconds of audio it sees, then silence."""

    def __init__(self) -> None:
        super().__init__(sample_rate=SAMPLE_RATE, params=VADParams(start_secs=0.1, stop_secs=0.2))
        self._heard_s = 0.0

    def num_frames_required(self) -> int:
        return int(SAMPLE_RATE * FRAME_S)

    def voice_confidence(self, buffer: bytes) -> float:
        self._heard_s += len(buffer) / 2 / SAMPLE_RATE
        return 1.0 if self._heard_s <= SPEECH_S else 0.0


class FakeSTTService(SegmentedSTTService):
    """Transcribes each speech segment as the same sentence after a fixed delay."""

    def __init__(self) -> None:
        super().__init__(
            sample_rate=SAMPLE_RATE,
            trailing_silence_secs=0,
            settings=STTSettings(model="fake-stt", language=None),
        )

    def can_generate_metrics(self) -> bool:
        return True

    @traced_stt
    async def _handle_transcription(self, transcript: str, is_final: bool, language: object = None) -> None:
        pass

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        await self.start_processing_metrics()
        await asyncio.sleep(STT_DELAY_S)
        await self.stop_processing_metrics()
        await self._handle_transcription(USER_TEXT, True)
        yield TranscriptionFrame(USER_TEXT, self._user_id, time_now_iso8601(), None)


class FakeLLMService(LLMService):
    """Streams a fixed reply after a fixed time to first token, then reports token usage."""

    def __init__(self) -> None:
        # Pipecat asks every service to set each field; None marks the ones a fake does not use.
        unsupported = dict.fromkeys(
            [
                "system_instruction",
                "temperature",
                "max_tokens",
                "top_p",
                "top_k",
                "frequency_penalty",
                "presence_penalty",
                "seed",
                "user_turn_completion_config",
            ]
        )
        super().__init__(
            settings=LLMSettings(
                model="gpt-4o-mini", filter_incomplete_user_turns=False, extra={}, **unsupported
            )
        )

    def can_generate_metrics(self) -> bool:
        return True

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if not isinstance(frame, LLMContextFrame):
            await self.push_frame(frame, direction)
            return
        await self.push_frame(LLMFullResponseStartFrame())
        await self.start_processing_metrics()
        await self._process_context(frame.context)
        await self.stop_processing_metrics()
        await self.push_frame(LLMFullResponseEndFrame())

    @traced_llm
    async def _process_context(self, context: LLMContext) -> None:
        await self.start_ttfb_metrics()
        await asyncio.sleep(LLM_TTFT_S)
        await self.stop_ttfb_metrics()
        for word in REPLY_TEXT.split(" "):
            await self.push_frame(LLMTextFrame(word + " "))
            await asyncio.sleep(0.02)
        await self.start_llm_usage_metrics(
            LLMTokenUsage(prompt_tokens=58, completion_tokens=11, total_tokens=69)
        )


class FakeTTSService(TTSService):
    """Returns silence for each sentence after a fixed time to first byte."""

    def __init__(self) -> None:
        # Like Pipecat's HTTP services, the base class opens and closes each audio context.
        super().__init__(
            sample_rate=24000,
            push_start_frame=True,
            push_stop_frames=True,
            settings=TTSSettings(model="fake-tts", voice=None, language=None),
        )

    def can_generate_metrics(self) -> bool:
        return True

    @traced_tts
    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        # The base service times the first byte: from the audio context opening to the first chunk.
        await asyncio.sleep(TTS_TTFB_S)
        await self.start_tts_usage_metrics(text)
        chunk = b"\x00\x00" * (self.sample_rate // 50)  # 20 ms
        for _ in range(int(REPLY_AUDIO_S * 50)):
            yield TTSAudioRawFrame(chunk, self.sample_rate, 1, context_id=context_id)
            await asyncio.sleep(0.005)  # a provider streams faster than real time, not all at once


class MicInput(BaseInputTransport):
    """Feeds 20 ms frames in real time: SPEECH_S seconds of tone, then silence."""

    async def start(self, frame: StartFrame) -> None:
        await super().start(frame)
        await self.set_transport_ready(frame)
        self.create_task(self._feed())

    async def _feed(self) -> None:
        silence = b"\x00\x00" * int(SAMPLE_RATE * FRAME_S)
        for i in range(int(RUN_S / FRAME_S)):
            audio = TONE if i * FRAME_S < SPEECH_S else silence
            await self.push_audio_frame(InputAudioRawFrame(audio, SAMPLE_RATE, 1))
            await asyncio.sleep(FRAME_S)


class NullOutput(BaseOutputTransport):
    """Plays the bot's audio nowhere, taking as long as a speaker would."""

    async def start(self, frame: StartFrame) -> None:
        await super().start(frame)
        await self.set_transport_ready(frame)

    async def write_audio_frame(self, frame: OutputAudioRawFrame) -> bool:
        await asyncio.sleep(len(frame.audio) / 2 / frame.sample_rate)  # as long as a speaker takes
        return True


async def _run_turn() -> None:
    params = TransportParams(audio_in_enabled=True, audio_out_enabled=True, audio_in_sample_rate=SAMPLE_RATE)
    context = LLMContext([{"role": "system", "content": "You answer questions about the city museum."}])
    aggregators = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=ScriptedVAD(),
            user_turn_strategies=UserTurnStrategies(
                start=[VADUserTurnStartStrategy()],
                stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.3)],
            ),
        ),
    )
    pipeline = Pipeline(
        [
            MicInput(params),
            FakeSTTService(),
            aggregators.user(),
            FakeLLMService(),
            FakeTTSService(),
            NullOutput(params),
            aggregators.assistant(),
        ]
    )
    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(enable_metrics=True, enable_usage_metrics=True),
        enable_tracing=True,
        enable_rtvi=False,
        conversation_id="conversation-1",
    )

    async def end_after_run() -> None:
        await asyncio.sleep(RUN_S)
        await worker.stop_when_done()

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    await asyncio.gather(runner.run(), end_after_run())


def main(out: Path) -> None:
    with recording("voice-agent", out) as provider:
        trace.set_tracer_provider(provider)
        asyncio.run(_run_turn())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
