"""An evaluation score attached to an agent run, as the gen_ai.evaluation.result event carries it."""

from dataclasses import dataclass

from beacon.domain.spans import AttributeValue


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    name: str
    score: float
    trace_id: str
    span_id: str
    commit: str
    time_ns: int
    label: str | None = None
    explanation: str | None = None
    model: str | None = None  # the model that judged; the conventions have no name for it

    def summary(self) -> str:
        label = f" ({self.label})" if self.label else ""
        return f"gen_ai.evaluation.result {self.name}={self.score:g}{label} @ {self.commit}"

    def attributes(self) -> dict[str, AttributeValue]:
        attrs: dict[str, AttributeValue] = {
            "gen_ai.evaluation.name": self.name,
            "gen_ai.evaluation.score.value": float(self.score),
            "vcs.ref.head.revision": self.commit,
        }
        if self.label is not None:
            attrs["gen_ai.evaluation.score.label"] = self.label
        if self.explanation is not None:
            attrs["gen_ai.evaluation.explanation"] = self.explanation
        if self.model is not None:
            attrs["beacon.evaluation.model"] = self.model
        return attrs
