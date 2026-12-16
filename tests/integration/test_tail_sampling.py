"""examples/tail-sampling: Beacon before a tail-sampling collector.

Derived metrics must count every agent run while the sampler drops most traces, and every
failed run must survive sampling.
"""

import hashlib
import json
import os
import subprocess
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from beacon.adapters.collector import CollectorNormaliser, collector_available
from beacon.adapters.fixture_files import FixtureDirectory
from tests.conftest import ROOT

pytestmark = pytest.mark.collector
EXAMPLE = ROOT / "examples" / "tail-sampling"
TESTS = ROOT / "tests" / "collector"
RUNS = 30
FAILED = 4
ERROR = 2  # OTLP status code


@pytest.fixture
def network() -> Iterator[str]:
    if os.environ.get("BEACON_OTELCOL_BIN") or not collector_available():
        pytest.skip("chains two collector containers: needs docker")
    name = f"beacon-tail-sampling-{uuid.uuid4().hex[:8]}"
    subprocess.run(["docker", "network", "create", name], capture_output=True, check=True)
    yield name
    subprocess.run(["docker", "network", "rm", name], capture_output=True, check=False)


def _trace_id(run: int) -> str:
    return hashlib.sha256(f"run-{run}".encode()).hexdigest()[:32]


def _run(template: dict[str, Any], run: int) -> dict[str, Any]:
    """One agent run per trace; the first FAILED runs end with an error on invoke_agent."""
    payload = json.loads(json.dumps(template))
    for rs in payload["resourceSpans"]:
        for ss in rs["scopeSpans"]:
            for span in ss["spans"]:
                span["traceId"] = _trace_id(run)
                if run < FAILED and span["name"].startswith("invoke_agent"):
                    span["status"] = {"code": ERROR, "message": "tool budget exhausted"}
    return payload


def _histogram_count(collector: CollectorNormaliser, name: str) -> int:
    """Total count of a cumulative histogram: the latest count of each series, summed."""
    latest: dict[str, int] = {}
    for body in collector.output_metrics():
        for rm in body["resourceMetrics"]:
            for sm in rm["scopeMetrics"]:
                for metric in sm["metrics"]:
                    if metric["name"] != name:
                        continue
                    for dp in metric["histogram"]["dataPoints"]:
                        key = json.dumps(dp.get("attributes", []), sort_keys=True)
                        latest[key] = max(latest.get(key, 0), int(dp["count"]))
    return sum(latest.values())


def _wait_for(predicate: Any, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not predicate():
        time.sleep(0.2)


def test_metrics_count_every_run_while_the_sampler_drops_traces(
    network: str, fixtures: FixtureDirectory
) -> None:
    template = next(f for f in fixtures.all() if f.name == "pydantic-ai").payload
    spans_per_run = sum(len(ss["spans"]) for rs in template["resourceSpans"] for ss in rs["scopeSpans"])
    runs = [_run(template, i) for i in range(RUNS)]
    every = {_trace_id(i) for i in range(RUNS)}
    failed = {_trace_id(i) for i in range(FAILED)}

    sampler = CollectorNormaliser(
        collector_dir=EXAMPLE,
        base_configs=["sampler.yaml"],
        overrides=(TESTS / "sampler-file-export.yaml",),
        env={"SAMPLER_DECISION_WAIT": "1s", "SAMPLER_PERCENT": "10", "SAMPLER_LOG_LEVEL": "warn"},
        network=network,
        alias="sampler",
    )
    beacon = CollectorNormaliser(
        overrides=(TESTS / "file-export.yaml", EXAMPLE / "beacon.yaml"),
        env={"BEACON_SAMPLER_ENDPOINT": "sampler:4317"},
        network=network,
    )
    with sampler, beacon:
        for payload in runs:
            beacon.post("/v1/traces", payload)

        _wait_for(lambda: _histogram_count(beacon, "gen_ai.invoke_agent.duration") >= RUNS)
        assert _histogram_count(beacon, "gen_ai.invoke_agent.duration") == RUNS
        assert _histogram_count(beacon, "gen_ai.client.operation.duration") == 2 * RUNS

        _wait_for(lambda: failed <= {s.trace_id for s in sampler.output_spans(every)})
        time.sleep(5)  # let the decisions on the remaining traces land
        kept = sampler.output_spans(every)
        kept_ids = {s.trace_id for s in kept}
        assert not beacon.output_spans(every), "Beacon sends traces to the sampler, not to its own export"

    assert failed <= kept_ids, "every failed run survives sampling"
    assert len(kept_ids) < RUNS, "the sampler drops traces"
    assert len(kept) == spans_per_run * len(kept_ids), "kept traces arrive whole"
