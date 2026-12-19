"""The benchmark's rule chain stays the collector's, minus the step that answers asynchronously."""

import re
from pathlib import Path

from tests.conftest import ROOT


def _rule_chain(path: Path) -> list[str]:
    text = path.read_text()
    block = re.search(
        r"^    traces/normalise:\n(?:      .*\n)*?      processors:\n((?:        - .*\n)+)", text, re.M
    )
    assert block, f"no traces/normalise processors list in {path}"
    return [line.split("- ", 1)[1].strip() for line in block.group(1).splitlines()]


def test_groupbytrace_runs_before_every_rule() -> None:
    chain = _rule_chain(ROOT / "collector" / "config.yaml")
    rules = [p for p in chain if p.startswith("transform/")]
    assert chain.index("groupbytrace") < chain.index(rules[0])


def test_bench_chain_is_the_collector_chain_without_groupbytrace() -> None:
    chain = _rule_chain(ROOT / "collector" / "config.yaml")
    bench = _rule_chain(ROOT / "tests" / "collector" / "synchronous.yaml")
    assert bench == [p for p in chain if p != "groupbytrace"]


def test_collector_image_loads_every_rule_file() -> None:
    """The image lists its rule files one by one; a new rule file must be added there too."""
    listed = re.findall(r"/etc/beacon/rules/([\w.-]+\.yaml)", (ROOT / "collector" / "Dockerfile").read_text())
    on_disk = sorted(p.name for p in (ROOT / "collector" / "rules").glob("*.yaml"))
    assert sorted(listed) == on_disk


def test_tail_sampling_example_runs_the_image_config_then_its_override() -> None:
    """The example's compose file repeats the image's command; it must not fall behind it."""
    image = re.findall(r'"(--config=[^"]+)"', (ROOT / "collector" / "Dockerfile").read_text())
    compose = (ROOT / "examples" / "tail-sampling" / "compose.yaml").read_text()
    example = re.findall(r"^      - (--config=\S+)$", compose, re.M)
    assert example == [*image, "--config=/etc/beacon-examples/tail-sampling.yaml"]


def test_message_text_is_removed_before_the_trace_store_whatever_the_switch_says() -> None:
    text = (ROOT / "collector" / "config.yaml").read_text()
    store = re.search(r"^    traces:\n(?:      .*\n)+", text, re.M)
    assert store
    assert "transform/privacy," in store.group()
    privacy = (ROOT / "collector" / "rules" / "privacy.yaml").read_text()
    unconditional = privacy.split("transform/privacy:")[1].split("transform/privacy_serve:")[0]
    assert "conditions" not in unconditional
    assert "BEACON_CAPTURE_CONTENT" not in unconditional
