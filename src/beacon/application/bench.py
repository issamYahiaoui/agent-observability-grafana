"""Use case: measure what the normalisation rules add to the collector's time per span.

The same batch is posted to a collector running Beacon's rules and to one running with every
rule processor removed; the difference in request time, divided by the batch's span count, is
the overhead per span. Warm-up requests are discarded; at least 30 measured runs are kept.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from beacon.domain.stats import percentile

type Post = Callable[[Mapping[str, Any]], float]


@dataclass(frozen=True, slots=True)
class BenchResult:
    spans_per_batch: int
    runs: int
    rules_s: list[float]
    passthrough_s: list[float]

    def overhead_us_per_span(self, p: float) -> float:
        return (percentile(self.rules_s, p) - percentile(self.passthrough_s, p)) / self.spans_per_batch * 1e6

    def per_span_us(self, samples: Sequence[float], p: float) -> float:
        return percentile(samples, p) / self.spans_per_batch * 1e6


def measure(post: Post, batch: Mapping[str, Any], runs: int, warmup: int) -> list[float]:
    for _ in range(warmup):
        post(batch)
    return [post(batch) for _ in range(runs)]


def run_bench(
    rules: Post, passthrough: Post, batch: Mapping[str, Any], *, spans: int, runs: int = 30, warmup: int = 5
) -> BenchResult:
    if runs < 30:
        raise ValueError("at least 30 measured runs are required")
    # interleave rounds so drift on the machine affects both sides alike
    rules_s: list[float] = []
    passthrough_s: list[float] = []
    measure(rules, batch, 0, warmup)
    measure(passthrough, batch, 0, warmup)
    for _ in range(runs):
        rules_s += measure(rules, batch, 1, 0)
        passthrough_s += measure(passthrough, batch, 1, 0)
    return BenchResult(spans, runs, rules_s, passthrough_s)
