"""What a judge model is asked about a finished run, and what its answers are worth.

The model only answers yes/no questions. The score is worked out here, so text in a conversation can
at worst make one answer wrong; it cannot invent a score or another evaluation.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from beacon.domain.content import ContentLine, join_lines
from beacon.domain.redaction import Redactor
from beacon.domain.spans import Span
from beacon.domain.trajectory import complete_trajectory

#: The longest run a judge is sent, and the longest single text in it, in characters of JSON.
MAX_RUN = 60_000
MAX_TEXT = 8_000


@dataclass(frozen=True, slots=True)
class Question:
    """`key` is the evaluation's name."""

    key: str
    text: str


ANSWERS_QUESTION = Question(
    "answers_question", "Does the answer give the user what they asked for? Saying that it cannot is a no."
)
SUPPORTED_BY_TOOLS = Question(
    "supported_by_tools",
    "Is every fact in the answer that the user did not already state supported by a tool result?",
)


@dataclass(frozen=True, slots=True)
class Answer:
    key: str
    value: bool
    reason: str


@dataclass(frozen=True, slots=True)
class JudgeTask:
    """One run as the judge reads it."""

    trace_id: str
    span_id: str
    end_ns: int
    commit: str
    questions: tuple[Question, ...]
    run: str


def sampled(trace_id: str, rate: float) -> bool:
    """The same answer for a trace every time. Hashed, because some SDKs do not send random trace ids."""
    return int(hashlib.sha256(trace_id.encode()).hexdigest()[:8], 16) < rate * 2**32


def judge_task(spans: Sequence[Span], lines: Sequence[ContentLine]) -> JudgeTask | None:
    """None when the run has no captured question or no answer. Common secrets are masked."""
    completed = complete_trajectory(spans, lines)
    asked = [x.content for x in join_lines(spans, lines) if (x.kind, x.role) == ("message", "user")]
    if completed is None or not asked or not completed[0].final_answer:
        return None
    trajectory, missing = completed
    cut = bool(missing.arguments or missing.results)

    def clip(value: Any) -> str:
        nonlocal cut
        masked = Redactor().value(value)
        text = masked if isinstance(masked, str) else json.dumps(masked, ensure_ascii=False)
        cut = cut or len(text) > MAX_TEXT
        return text[:MAX_TEXT]

    calls = [
        {"tool": s.name, "arguments": clip(s.arguments), "result": clip(s.result), "error": s.error}
        for s in trajectory.steps
        if s.type == "tool_call"
    ]
    asked_for, answer = clip(asked[-1]), clip(trajectory.final_answer)
    while len(json.dumps(calls)) > MAX_RUN - 2 * MAX_TEXT:
        calls.pop(0)
        cut = True
    # With a result missing or shortened, a supported fact would look invented.
    questions = (ANSWERS_QUESTION, SUPPORTED_BY_TOOLS) if calls and not cut else (ANSWERS_QUESTION,)
    run = {"user_asked": asked_for, "tool_calls": calls, "answer": answer}
    root = next(s for s in spans if s.span_id == trajectory.root_span_id)
    commit = str(root.resource.get("vcs.ref.head.revision") or "unknown")
    text = json.dumps(run, ensure_ascii=False)
    return JudgeTask(trajectory.run_id, root.span_id, root.end_ns, commit, questions, text)
