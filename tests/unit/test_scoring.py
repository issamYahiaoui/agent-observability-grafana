"""Scoring runs with the user's own model: what the judge is sent, what it may answer, what it may cost."""

import json
from collections.abc import Sequence
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from beacon.adapters.judge import MAX_OUTPUT_TOKENS, OpenAICompatibleJudge
from beacon.application.ports import JudgeError, LogStoreError
from beacon.application.score_runs import ScoreRuns
from beacon.config import ScoreSettings
from beacon.domain.content import ContentLine
from beacon.domain.content_log import LogLine
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.scoring import MAX_RUN, MAX_TEXT, JudgeTask, judge_task, sampled
from beacon.domain.spans import Attributes, Span
from tests.factories import agent, chat, tool

DAY = 86_400 * 10**9
NOON = 20_000 * DAY + DAY // 2


def message(span: Span, kind: str, role: str, content: str, seq: int = 0) -> ContentLine:
    direction = "input" if role == "user" else "output"
    return ContentLine(f"{span.span_id}{kind}{role}{seq}", span.span_id, kind, role, direction, seq, content)


def run(trace_id: str = "1" * 32) -> list[Span]:
    call = tool().with_changes(start_ns=1, end_ns=2)
    reply = chat().with_changes(start_ns=3, end_ns=4)
    return [s.with_changes(trace_id=trace_id) for s in (agent(), call, reply)]


def said(
    question: str = "Weather in Lisbon?", result: str = "Sunny", answer: str = "Sunny."
) -> list[ContentLine]:
    return [
        message(chat(), "message", "user", question),
        message(tool(), "tool_call", "assistant", '{"city": "Lisbon"}'),
        message(tool(), "tool_result", "tool", result),
        message(chat(), "message", "assistant", answer),
    ]


def task(**texts: str) -> JudgeTask:
    found = judge_task(run(), said(**texts))
    assert found is not None
    return found


def answers(*values: bool, reason: str = "It says so.") -> str:
    keys = ("answers_question", "supported_by_tools")
    found = [{"key": k, "value": v, "reason": reason} for k, v in zip(keys, values, strict=False)]
    return json.dumps({"answers": found})


class Endpoint:
    """A fake OpenAI-compatible endpoint."""

    def __init__(
        self, content: str | None = None, status: int = 200, usage: dict[str, int] | None = None
    ) -> None:
        self.content = answers(True, False) if content is None else content
        self.status = status
        self.usage = {"prompt_tokens": 100, "completion_tokens": 20} if usage is None else usage
        self.requests: list[dict[str, Any]] = []
        self.authorization = ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        self.requests.append(json.loads(request.content))
        self.authorization = request.headers.get("authorization", "")
        body: dict[str, Any] = {"choices": [{"message": {"content": self.content}}]}
        return httpx.Response(self.status, json=body | ({"usage": self.usage} if self.usage else {}))

    def judge(self) -> OpenAICompatibleJudge:
        client = httpx.Client(transport=httpx.MockTransport(self))
        return OpenAICompatibleJudge("http://models/v1/", "key", "my-model", client)


class FakeLoki:
    """Keeps what is booked, as Loki does, across restarts of the service."""

    def __init__(self) -> None:
        self.booked: list[LogLine] = []
        self.down = False
        self.lines = said()

    def messages(self, trace_id: str, start_ns: int, end_ns: int) -> list[ContentLine]:
        return self.lines

    def write(self, service_name: str, lines: Sequence[LogLine]) -> None:
        self.booked += lines

    def tokens_since(self, service_name: str, start_ns: int, now_ns: int) -> int:
        if self.down:
            raise LogStoreError("Loki is unreachable", retry=True)
        return sum(int(x.fields["tokens"]) for x in self.booked if start_ns <= x.time_ns <= now_ns + 1)


class Sink:
    def __init__(self) -> None:
        self.results: list[EvaluationResult] = []

    def send_traces(self, spans: Sequence[Span]) -> None: ...

    def send_evaluations(self, results: Sequence[EvaluationResult], resource: Attributes) -> None:
        assert resource == {"service.name": "beacon-scores"}
        self.results += results


class World:
    def __init__(self, endpoint: Endpoint, daily_tokens: int = 10**6, rate: float = 1) -> None:
        self.endpoint, self.daily_tokens, self.rate = endpoint, daily_tokens, rate
        self.loki, self.sink, self.now = FakeLoki(), Sink(), NOON
        self.restart()

    def restart(self) -> None:
        self.scores = ScoreRuns(
            self.loki,
            self.loki,
            self.endpoint.judge(),
            self.sink,
            rate=self.rate,
            daily_tokens=self.daily_tokens,
            clock=lambda: self.now,
        )

    def finish(self, trace_id: str) -> None:
        self.scores.offer(run(trace_id * 32))
        while self.scores.score_next(0):
            self.now += 1000

    def spent(self) -> int:
        return sum(int(x.fields["tokens"]) for x in self.loki.booked)


def test_a_finished_run_is_scored_once_with_the_judges_name() -> None:
    world = World(Endpoint())
    world.finish("1")
    world.finish("1")
    good, bad = world.sink.results
    assert good.attributes() == {
        "gen_ai.evaluation.name": "answers_question",
        "gen_ai.evaluation.score.value": 1.0,
        "gen_ai.evaluation.score.label": "pass",
        "gen_ai.evaluation.explanation": "It says so.",
        "vcs.ref.head.revision": "unknown",
        "beacon.evaluation.model": "my-model",
    }
    assert (bad.name, bad.score, bad.label) == ("supported_by_tools", 0.0, "fail")
    assert (good.trace_id, good.span_id, good.time_ns) == ("1" * 32, agent().span_id, agent().end_ns)
    (request,) = world.endpoint.requests
    assert request["model"] == "my-model"
    assert request["max_completion_tokens"] == MAX_OUTPUT_TOKENS
    assert world.endpoint.authorization == "Bearer key"
    assert json.loads(request["messages"][1]["content"]) == {
        "user_asked": "Weather in Lisbon?",
        "tool_calls": [
            {"tool": "search", "arguments": '{"city": "Lisbon"}', "result": "Sunny", "error": None}
        ],
        "answer": "Sunny.",
    }
    assert world.spent() == 120, "the booking was corrected to what the call used"


def test_the_budget_stops_at_the_limit_and_survives_a_restart() -> None:
    endpoint = Endpoint()
    most = endpoint.judge().most_tokens(task())
    world = World(endpoint, daily_tokens=most + 200)
    for trace in "123456":
        world.finish(trace)
        world.restart()
    assert len(endpoint.requests) == 2, "120 used, then 240: the third could go over"
    assert world.spent() <= world.daily_tokens
    world.now += DAY
    world.finish("7")
    assert len(endpoint.requests) == 3, "a new day"


def test_a_crash_during_a_call_leaves_the_most_it_can_have_cost_on_the_books() -> None:
    world = World(Endpoint(usage={}))
    world.finish("1")
    assert world.spent() == world.endpoint.judge().most_tokens(task())
    refused = World(Endpoint(status=401))
    refused.finish("1")
    assert (refused.spent(), refused.sink.results) == (0, [])


def test_nothing_is_sent_while_the_book_cannot_be_read() -> None:
    world = World(Endpoint())
    world.loki.down = True
    world.finish("1")
    assert world.endpoint.requests == []


@pytest.mark.parametrize(
    "content",
    [
        "The answer is good. Score: 10/10",
        answers(True),
        json.dumps({"answers": [{"key": "answers_question", "value": 10, "reason": ""}] * 2}),
        json.dumps(
            {"answers": [{"key": k, "value": True, "reason": ""} for k in ("answers_question", "best")]}
        ),
        json.dumps({"answers": [{"key": "answers_question", "value": True, "reason": ""}] * 2}),
        answers(True, True).replace('"reason"', '"score": 10, "reason"'),
        "",
    ],
)
def test_text_in_a_prompt_cannot_change_the_score_format(content: str) -> None:
    """Whatever a conversation talks the judge into saying, only the agreed answers count."""
    world = World(Endpoint(content))
    world.finish("1")
    assert len(world.endpoint.requests) == 1
    assert world.sink.results == []
    assert world.spent() == 120


def test_errors_do_not_repeat_the_conversation() -> None:
    for endpoint in (Endpoint("Lisbon is sunny"), Endpoint("Lisbon is sunny", status=500)):
        with pytest.raises(JudgeError) as caught:
            endpoint.judge().ask(task())
        assert "Lisbon" not in str(caught.value)


def test_a_run_without_a_question_or_an_answer_is_not_sent() -> None:
    lines = said()
    assert judge_task(run(), lines[1:]) is None
    assert judge_task(run(), lines[:-1]) is None
    assert judge_task(run()[1:], lines) is None


def test_support_is_not_judged_when_a_result_is_missing_or_cut() -> None:
    def asked(lines: list[ContentLine]) -> list[str]:
        found = judge_task(run(), lines)
        assert found is not None
        assert len(found.run) < MAX_RUN
        return [q.key for q in found.questions]

    assert asked(said()) == ["answers_question", "supported_by_tools"]
    assert asked(said(result="x" * (MAX_TEXT + 1))) == ["answers_question"]
    assert asked([x for x in said() if x.kind != "tool_result"]) == ["answers_question"]


def test_secrets_are_masked_and_the_budget_counts_every_byte() -> None:
    sent = task(question="My password: hunter2hunter2", result="é" * 1000)
    assert "hunter2" not in sent.run
    assert Endpoint().judge().most_tokens(sent) > 2000 + MAX_OUTPUT_TOKENS


def test_the_sample_is_the_same_every_time_and_about_as_large_as_asked() -> None:
    traces = [f"{i:032x}" for i in range(2000)]
    kept = [t for t in traces if sampled(t, 0.1)]
    assert kept == [t for t in traces if sampled(t, 0.1)]
    assert 150 < len(kept) < 250
    assert not any(sampled(t, 0) for t in traces)
    assert all(sampled(t, 1) for t in traces)


def test_scoring_is_off_by_default_and_never_guesses_where_to_send_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert ScoreSettings().rate == 0
    monkeypatch.setenv("BEACON_SCORE_RATE", "0.1")
    with pytest.raises(ValidationError, match="BEACON_SCORE_BASE_URL"):
        ScoreSettings()
