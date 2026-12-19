"""The real OpenTelemetry Collector, run with Beacon's rules, as a Normaliser.

Starts `otelcol-contrib` from BEACON_OTELCOL_BIN when set, otherwise the pinned Docker image,
with a test override that writes everything to OTLP/JSON files instead of the LGTM stack.
"""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import httpx

from beacon.adapters.otlp_json import parse_traces
from beacon.domain.spans import Span

COLLECTOR_IMAGE = "otel/opentelemetry-collector-contrib:0.166.0"
REPO_ROOT = Path(__file__).resolve().parents[3]


class CollectorUnavailableError(RuntimeError):
    """Neither docker nor an otelcol-contrib binary could be started."""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def collector_available() -> bool:
    if os.environ.get("BEACON_OTELCOL_BIN"):
        return Path(os.environ["BEACON_OTELCOL_BIN"]).exists()
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


def _trace_ids(payload: Mapping[str, Any]) -> set[str]:
    return {
        str(span["traceId"]).lower()
        for rs in payload.get("resourceSpans", [])
        for ss in rs.get("scopeSpans", [])
        for span in ss.get("spans", [])
    }


class CollectorNormaliser:
    """Context manager: starts the collector on enter, stops it on exit."""

    def __init__(
        self,
        collector_dir: Path = REPO_ROOT / "collector",
        overrides: Sequence[Path] = (
            REPO_ROOT / "tests" / "collector" / "file-export.yaml",
            REPO_ROOT / "tests" / "collector" / "serve-file-export.yaml",
        ),
        env: Mapping[str, str] | None = None,
        timeout_s: float = 15.0,
        base_configs: Sequence[str] | None = None,
        network: str | None = None,
        alias: str | None = None,
    ) -> None:
        """`base_configs` are file names in `collector_dir` that replace Beacon's config and rules,
        for running another collector (a sampler) the same way. `network` and `alias` attach the
        container to a Docker network under that name, so two collectors can be chained."""
        self._collector_dir = collector_dir
        self._overrides = list(overrides)
        self._env = dict(env or {})
        self._timeout_s = timeout_s
        self._base_configs = list(base_configs) if base_configs is not None else None
        self._network = network
        self._alias = alias
        self._out = Path(tempfile.mkdtemp(prefix="beacon-out-"))
        self._out.chmod(0o777)
        self._port = _free_port()
        self._container: str | None = None
        self._process: subprocess.Popen[bytes] | None = None

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    def _configs(self, root: str, overrides: Sequence[str]) -> list[str]:
        if self._base_configs is None:
            rules = sorted(p.name for p in (self._collector_dir / "rules").glob("*.yaml"))
            base = ["config.yaml", *(f"rules/{r}" for r in rules)]
        else:
            base = self._base_configs
        return [*(f"--config={root}/{b}" for b in base), *(f"--config={o}" for o in overrides)]

    def __enter__(self) -> Self:
        env = {"BEACON_COLLECTOR_LOG_LEVEL": "warn", **self._env}
        binary = os.environ.get("BEACON_OTELCOL_BIN")
        if binary:
            local: list[str] = []
            for i, override in enumerate(self._overrides):
                copy = self._out / f"override-{i}.yaml"
                copy.write_text(override.read_text().replace("/out/", f"{self._out}/"))
                local.append(str(copy))
            # Several local collectors may run at once; only Docker gives each its own port 8888.
            quiet = "--set=service::telemetry::metrics::level=none"
            args = [binary, *self._configs(str(self._collector_dir), local), quiet]
            env |= {
                "BEACON_HTTP_ENDPOINT": f"127.0.0.1:{self._port}",
                "BEACON_GRPC_ENDPOINT": f"127.0.0.1:{_free_port()}",
            }
            self._process = subprocess.Popen(args, env={**os.environ, **env})
        else:
            if not collector_available():
                raise CollectorUnavailableError("docker is not available and BEACON_OTELCOL_BIN is not set")
            cmd = [
                "docker",
                "run",
                "-d",
                "--rm",
                "-p",
                f"127.0.0.1:{self._port}:4318",
                "-v",
                f"{self._collector_dir}:/etc/beacon:ro",
                "-v",
                f"{self._out}:/out",
            ]
            mounted: list[str] = []
            for i, override in enumerate(self._overrides):
                cmd += ["-v", f"{override.resolve()}:/etc/beacon-override/{i}-{override.name}:ro"]
                mounted.append(f"/etc/beacon-override/{i}-{override.name}")
            if self._network:
                cmd += ["--network", self._network]
            if self._alias:
                cmd += ["--network-alias", self._alias]
            for key, value in env.items():
                cmd += ["-e", f"{key}={value}"]
            cmd += [
                COLLECTOR_IMAGE,
                *self._configs("/etc/beacon", mounted),
            ]
            self._container = subprocess.run(cmd, capture_output=True, check=True, text=True).stdout.strip()
        self._wait_ready()
        return self

    def _wait_ready(self) -> None:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                if httpx.post(f"{self.endpoint}/v1/traces", json={}, timeout=1).status_code == 200:
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.25)
        raise CollectorUnavailableError(f"collector did not become ready:\n{self.logs()}")

    def logs(self) -> str:
        if self._container:
            done = subprocess.run(
                ["docker", "logs", self._container], capture_output=True, text=True, check=False
            )
            return done.stdout + done.stderr
        return ""

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._container:
            subprocess.run(["docker", "rm", "-f", self._container], capture_output=True, check=False)
        if self._process:
            self._process.terminate()
            self._process.wait(timeout=10)
        shutil.rmtree(self._out, ignore_errors=True)

    def post(self, path: str, payload: Mapping[str, Any]) -> float:
        """POST OTLP/JSON and return the request's wall time in seconds."""
        started = time.perf_counter()
        response = httpx.post(f"{self.endpoint}{path}", json=dict(payload), timeout=10)
        elapsed = time.perf_counter() - started
        response.raise_for_status()
        return elapsed

    def _read(self, name: str) -> list[dict[str, Any]]:
        path = self._out / name
        if not path.exists():
            return []
        # the collector may be in the middle of a line: leave that one for the next read
        whole, _, _ = path.read_text(errors="replace").rpartition("\n")
        return [json.loads(line) for line in whole.split("\n") if line.strip()]

    def output_spans(self, trace_ids: set[str]) -> list[Span]:
        spans = [s for body in self._read("traces.jsonl") for s in parse_traces(body)]
        return [s for s in spans if s.trace_id in trace_ids]

    def served_spans(self, trace_ids: set[str]) -> list[Span]:
        """What `beacon serve` would have received for these traces."""
        spans = [s for body in self._read("serve.jsonl") for s in parse_traces(body)]
        return [s for s in spans if s.trace_id in trace_ids]

    def raw_output(self, name: str) -> str:
        """Everything the collector has written for one signal so far, as text."""
        path = self._out / name
        return path.read_text() if path.exists() else ""

    def output_metrics(self) -> list[dict[str, Any]]:
        return self._read("metrics.jsonl")

    def output_logs(self) -> list[dict[str, Any]]:
        return self._read("logs.jsonl")

    def normalise(self, payload: Mapping[str, Any]) -> list[Span]:
        ids = _trace_ids(payload)
        expected = sum(
            len(ss.get("spans", []))
            for rs in payload.get("resourceSpans", [])
            for ss in rs.get("scopeSpans", [])
        )
        self.post("/v1/traces", payload)
        deadline = time.monotonic() + self._timeout_s
        while time.monotonic() < deadline:
            spans = self.output_spans(ids)
            if len(spans) >= expected:
                return spans
            time.sleep(0.1)
        raise TimeoutError(f"collector wrote {len(self.output_spans(ids))} of {expected} spans")
