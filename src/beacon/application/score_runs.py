"""Use case: let the user's own model judge a sample of finished runs, inside a daily token budget."""

import json
import logging
import queue
from collections import deque
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from beacon.application.ports import ContentSource, Judge, JudgeError, LogStoreError, SpendLog, TelemetrySink
from beacon.domain.content_log import LogLine
from beacon.domain.evaluation import EvaluationResult
from beacon.domain.scoring import JudgeTask, judge_task, sampled
from beacon.domain.spans import Span

log = logging.getLogger("beacon.serve")
SCORES_SERVICE = "beacon-scores"
BUDGET_SERVICE = "beacon-score-budget"


class ScoreRuns:
    """Runs are offered by one thread and judged by another, so a slow model holds nothing up.

    The most a call can cost is booked before it is made and corrected afterwards. The book is kept in
    Loki, so the limit holds across restarts; when it cannot be read or written, nothing is scored.
    """

    def __init__(
        self,
        content: ContentSource,
        spend: SpendLog,
        judge: Judge,
        sink: TelemetrySink,
        *,
        rate: float,
        daily_tokens: int,
        clock: Callable[[], int],
    ) -> None:
        self._content = content
        self._spend = spend
        self._judge = judge
        self._sink = sink
        self._rate = rate
        self._daily_tokens = daily_tokens
        self._clock = clock
        self._waiting: queue.Queue[list[Span]] = queue.Queue(maxsize=100)
        self._offered: deque[str] = deque(maxlen=10_000)  # a late span makes a run finish again
        self._stopped_on = ""

    def offer(self, spans: Sequence[Span]) -> None:
        trace_id = spans[0].trace_id
        if not sampled(trace_id, self._rate) or trace_id in self._offered:
            return
        self._offered.append(trace_id)
        try:
            self._waiting.put_nowait(list(spans))
        except queue.Full:
            log.warning("the judge is too slow: a run was not scored")

    def score_next(self, timeout_s: float) -> bool:
        """Scores one waiting run; False when none came in time."""
        try:
            spans = self._waiting.get(timeout=timeout_s)
        except queue.Empty:
            return False
        try:
            self._score(spans)
        except (JudgeError, LogStoreError) as err:
            log.warning("a run was not scored: %s", err)
        return True

    def _score(self, spans: list[Span]) -> None:
        start, end = min(s.start_ns for s in spans), max(s.end_ns for s in spans)
        task = judge_task(spans, self._content.messages(spans[0].trace_id, start, end))
        if task is None:
            return
        booked = self._judge.most_tokens(task)
        now = self._clock()
        if not self._fits(booked, now):
            return
        self._book(task, booked, now)
        try:
            verdict = self._judge.ask(task)
        except JudgeError as err:
            if err.tokens is not None:
                self._book(task, err.tokens - booked, now + 1)
            raise
        if verdict.tokens is not None:
            # on the time of the booking, so that a call around midnight stays on one day
            self._book(task, verdict.tokens - booked, now + 1)
        self._sink.send_evaluations(
            [
                EvaluationResult(
                    name=a.key,
                    score=float(a.value),
                    trace_id=task.trace_id,
                    span_id=task.span_id,
                    commit=task.commit,
                    time_ns=task.end_ns,
                    label="pass" if a.value else "fail",
                    explanation=a.reason,
                    model=self._judge.model,
                )
                for a in verdict.answers
            ],
            {"service.name": SCORES_SERVICE},
        )

    def _fits(self, tokens: int, now: int) -> bool:
        today = datetime.fromtimestamp(now / 1e9, UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        if self._spend.tokens_since(BUDGET_SERVICE, int(today.timestamp()) * 10**9, now) + tokens <= (
            self._daily_tokens
        ):
            return True
        day = today.date().isoformat()
        if self._stopped_on != day:
            self._stopped_on = day
            log.warning("the scoring budget of %d tokens is used up for %s (UTC)", self._daily_tokens, day)
        return False

    def _book(self, task: JudgeTask, tokens: int, time_ns: int) -> None:
        if tokens:
            body = json.dumps({"tokens": tokens, "model": self._judge.model, "trace_id": task.trace_id})
            self._spend.write(BUDGET_SERVICE, [LogLine(time_ns, body, {"tokens": str(tokens)})])
