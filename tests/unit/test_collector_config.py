"""The benchmark's rule chain stays the collector's, minus the step that answers asynchronously."""

import re
from pathlib import Path

from tests.conftest import ROOT


def _trace_processors(path: Path) -> list[str]:
    text = path.read_text()
    block = re.search(r"^    traces:\n(?:      .*\n)*?      processors:\n((?:        - .*\n)+)", text, re.M)
    assert block, f"no traces processors list in {path}"
    return [line.split("- ", 1)[1].strip() for line in block.group(1).splitlines()]


def test_groupbytrace_runs_before_every_rule() -> None:
    chain = _trace_processors(ROOT / "collector" / "config.yaml")
    rules = [p for p in chain if p.startswith("transform/")]
    assert chain.index("groupbytrace") < chain.index(rules[0])


def test_bench_chain_is_the_collector_chain_without_groupbytrace() -> None:
    chain = _trace_processors(ROOT / "collector" / "config.yaml")
    bench = _trace_processors(ROOT / "tests" / "collector" / "synchronous.yaml")
    assert bench == [p for p in chain if p != "groupbytrace"]
