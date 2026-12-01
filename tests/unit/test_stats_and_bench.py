import itertools

import pytest

from beacon.application.bench import run_bench
from beacon.domain.stats import percentile


def test_percentile_is_nearest_rank() -> None:
    samples = [float(x) for x in range(1, 101)]
    assert percentile(samples, 50) == 50
    assert percentile(samples, 95) == 95
    assert percentile([3.0], 99) == 3.0


@pytest.mark.parametrize("p", [0, 101])
def test_percentile_rejects_out_of_range(p: float) -> None:
    with pytest.raises(ValueError, match="p must be"):
        percentile([1.0], p)


def test_percentile_rejects_empty() -> None:
    with pytest.raises(ValueError, match="no samples"):
        percentile([], 50)


def test_bench_reports_overhead_per_span_from_fixed_delay_fakes() -> None:
    rules_calls = itertools.count()
    result = run_bench(
        lambda _: next(rules_calls) * 0 + 0.003, lambda _: 0.001, {}, spans=10, runs=30, warmup=2
    )
    assert next(rules_calls) == 32
    assert result.overhead_us_per_span(50) == pytest.approx(200.0)
    assert result.per_span_us(result.passthrough_s, 95) == pytest.approx(100.0)


def test_bench_refuses_fewer_than_30_runs() -> None:
    with pytest.raises(ValueError, match="30"):
        run_bench(lambda _: 0.0, lambda _: 0.0, {}, spans=1, runs=10)
