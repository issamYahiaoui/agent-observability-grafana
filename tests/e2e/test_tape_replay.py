"""End to end: examples/tape-replay. A run recorded through Tape is exported, and its test replays offline.

Needs the compose stack started with BEACON_CAPTURE_CONTENT=true, BEACON_STACK=1, and BEACON_TAPE: the
`tape` program of https://github.com/issamYahiaoui/llm-replay-proxy.
"""

import os
import re
import shutil
import socket
import subprocess
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from beacon.cli import main
from tests.e2e.test_content import LOKI, OTLP, TEMPO, eventually

TAPE = os.environ.get("BEACON_TAPE", "")
pytestmark = pytest.mark.skipif(
    os.environ.get("BEACON_STACK") != "1" or (not TAPE and "CI" not in os.environ),
    reason="set BEACON_STACK=1 and BEACON_TAPE",
)
EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "tape-replay"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def _server(*command: str, port: int, folder: Path) -> Generator[None]:
    process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL)
    try:

        def listening() -> bool:
            with socket.socket() as s:
                return s.connect_ex(("127.0.0.1", port)) == 0

        assert eventually(listening, timeout=10), command
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


@contextmanager
def _provider(folder: Path) -> Generator[str]:
    port = _free_port()
    with _server(sys.executable, "fake_provider.py", str(port), port=port, folder=folder):
        yield f"http://127.0.0.1:{port}"


@contextmanager
def _tape(mode: str, folder: Path, *more: str) -> Generator[str]:
    port = _free_port()
    with _server(
        TAPE, "serve", "--mode", mode, "--listen", f"127.0.0.1:{port}", *more, port=port, folder=folder
    ):
        yield f"http://127.0.0.1:{port}"


def _agent(folder: Path, tape_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "TAPE_URL": tape_url, "BEACON_OTLP_URL": OTLP}
    return subprocess.run(
        [sys.executable, "agent.py", *args], cwd=folder, env=env, capture_output=True, text=True, check=False
    )


def _exported_tests(folder: Path) -> str:
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, check=False).stdout


def test_a_taped_run_is_exported_and_replays_without_a_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "example"
    shutil.copytree(EXAMPLE, folder)
    with _provider(folder) as provider, _tape("record", folder, "--upstream", provider) as tape:
        recorded = _agent(folder, tape)
    assert "I could not look up that order." in recorded.stdout, recorded.stderr
    found = re.search(r"trace id: ([0-9a-f]{32})", recorded.stdout)
    assert found is not None
    trace_id = found[1]
    assert len(list((folder / "tapes/where-is-my-order").glob("*.json"))) == 4

    monkeypatch.setenv("BEACON_TEMPO_URL", TEMPO)
    monkeypatch.setenv("BEACON_LOKI_URL", LOKI)
    monkeypatch.chdir(folder)
    # Loki takes the messages some seconds after Tempo takes the spans.
    assert eventually(lambda: main(["export-test", trace_id, "--force"]) == 0 and _complete(capsys))
    (data,) = folder.glob("order_agent_*.json")
    (test,) = folder.glob("test_order_agent_*.py")
    assert "tapes/where-is-my-order" in test.read_text()
    failed = _exported_tests(folder)
    assert "2 failed" in failed, failed

    # No provider from here on: the agent runs again on its tapes and fails for the same reason.
    data.unlink()
    with _tape("replay", folder) as tape:
        replayed = _agent(folder, tape, "--out", data.name)
        assert replayed.returncode == 0, replayed.stderr
        assert "2 failed" in _exported_tests(folder)

        # A fixed agent sends the tool's result, which was never recorded.
        agent = folder / "agent.py"
        agent.write_text(agent.read_text().replace("int(order_id)", 'int(order_id.removeprefix("A-"))'))
        assert "404" in _agent(folder, tape, "--out", data.name).stderr

    with _provider(folder) as provider, _tape("record-missing", folder, "--upstream", provider) as tape:
        assert _agent(folder, tape, "--out", data.name).returncode == 0
    assert len(list((folder / "tapes/where-is-my-order").glob("*.json"))) == 5

    with _tape("replay", folder) as tape:
        assert "Order A-1042 was delivered." in _agent(folder, tape, "--out", data.name).stdout
    passed = _exported_tests(folder)
    assert "2 passed" in passed, passed

    with pytest.raises(httpx.TransportError):
        httpx.get(provider)


def _complete(capsys: pytest.CaptureFixture[str]) -> bool:
    """Nothing was missing from the export: its one note is about the tapes."""
    notes = [x for x in capsys.readouterr().out.splitlines() if x.startswith("note: ")]
    return len(notes) == 1 and "on tape in tapes/where-is-my-order" in notes[0]
