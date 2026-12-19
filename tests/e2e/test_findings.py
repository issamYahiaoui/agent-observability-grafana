"""End to end: a looping run gets a finding, and its exported test fails for the same reason.

Needs the compose stack started with BEACON_CAPTURE_CONTENT=true, and BEACON_STACK=1.
"""

import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.otlp_json import encode_traces
from beacon.cli import main
from beacon.domain.sample import loop_tool, replay_trace
from tests.e2e.test_content import LOKI, OTLP, TEMPO, eventually

pytestmark = pytest.mark.skipif(os.environ.get("BEACON_STACK") != "1", reason="set BEACON_STACK=1")
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def _send(times: int) -> str:
    """One recorded run whose first tool call is made `times` times; returns its trace id."""
    recorded = FixtureDirectory(FIXTURES).traces()["pydantic-ai"]
    run = replay_trace(loop_tool(recorded, times), start_ns=time.time_ns() - 10**9, rng=random.Random())
    httpx.post(f"{OTLP}/v1/traces", json=encode_traces(run), timeout=30).raise_for_status()
    return run[0].trace_id


def _rules(trace_id: str) -> list[str]:
    r = httpx.get(
        f"{LOKI}/loki/api/v1/query_range",
        params={
            "query": f'{{service_name="beacon-findings"}} | trace_id="{trace_id}"',
            "start": time.time_ns() - 3600 * 10**9,
            "end": time.time_ns() + 10**9,
        },
        timeout=30,
    )
    r.raise_for_status()
    return [json.loads(body)["rule"] for s in r.json()["data"]["result"] for _, body in s["values"]]


def test_a_looping_run_gets_a_finding_and_an_exported_test_that_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("trajassert")
    healthy, looping = _send(1), _send(5)
    assert eventually(lambda: _rules(looping) == ["repeated_tool_call"])
    assert _rules(healthy) == []

    monkeypatch.setenv("BEACON_TEMPO_URL", TEMPO)
    monkeypatch.setenv("BEACON_LOKI_URL", LOKI)
    assert main(["export-test", healthy, "--out", str(tmp_path)]) == 1, "nothing to test in this run"
    assert main(["export-test", looping, "--out", str(tmp_path)]) == 0
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )
    assert run.returncode == 1, run.stdout
    assert "test_repeated_tool_call" in run.stdout
    assert "1 failed" in run.stdout
