"""Build the browser playground into site/dist/playground.

The playground runs Beacon's own Python (src/beacon) in Pyodide, served from this site: the
Pyodide runtime and the pydantic wheels are downloaded once into .cache/pyodide, checked against
the Pyodide lock file's sha256, and copied next to the page. Nothing is loaded from a CDN at
run time.
"""

import hashlib
import io
import json
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from beacon.adapters.otlp_json import encode_traces, parse_traces  # noqa: E402
from beacon.domain.fixtures import apply_snapshot  # noqa: E402
from beacon.domain.sample import loop_tool  # noqa: E402
from beacon.playground import inspect  # noqa: E402

PYODIDE_VERSION = "314.0.8"
PYODIDE_NPM = f"https://registry.npmjs.org/pyodide/-/pyodide-{PYODIDE_VERSION}.tgz"
PYODIDE_PACKAGES = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/"
RUNTIME_FILES = (
    "pyodide.mjs",
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
)
WHEELS = ("pydantic", "pydantic-core", "typing-extensions", "annotated-types", "typing-inspection")
CACHE = ROOT / ".cache" / "pyodide" / PYODIDE_VERSION

#: The recorded runs offered as presets: (fixture, normalised by the collector rules?, label).
PRESETS: tuple[tuple[str, bool, str], ...] = (
    ("pydantic-ai", True, "Pydantic AI run"),
    ("openai-agents", True, "OpenAI Agents SDK run"),
    ("openai-agents", False, "Same run, before Beacon"),
)

#: The preset that is also shown stuck in a loop. It must come first in PRESETS.
LOOPED = PRESETS[0][0]

#: The Python files the playground runs: the entry point, the OTLP reader and the whole domain, which is pure.
SOURCES = (
    "__init__.py",
    "playground.py",
    "adapters/__init__.py",
    "adapters/otlp_json.py",
    *sorted(f"domain/{path.name}" for path in (ROOT / "src/beacon/domain").glob("*.py")),
)


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as response:
        return response.read()


def _runtime() -> Path:
    """The Pyodide runtime files and wheels, downloaded once and verified."""
    if not all((CACHE / name).exists() for name in RUNTIME_FILES):
        CACHE.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(_download(PYODIDE_NPM)), mode="r:gz") as archive:
            for name in RUNTIME_FILES:
                member = archive.extractfile(f"package/{name}")
                if member is None:
                    raise RuntimeError(f"pyodide npm package has no {name}")
                (CACHE / name).write_bytes(member.read())
    lock = json.loads((CACHE / "pyodide-lock.json").read_text())
    for package in WHEELS:
        entry = lock["packages"][package]
        wheel = CACHE / entry["file_name"]
        if not wheel.exists():
            wheel.write_bytes(_download(PYODIDE_PACKAGES + entry["file_name"]))
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != entry["sha256"]:
            wheel.unlink()
            raise RuntimeError(f"{entry['file_name']} does not match the Pyodide lock file")
    return CACHE


def wheel_files() -> list[str]:
    lock = json.loads((_runtime() / "pyodide-lock.json").read_text())
    return [lock["packages"][p]["file_name"] for p in WHEELS]


def normalised_run(fixture: str) -> dict[str, Any]:
    """A fixture's recorded input with the collector's golden output applied: what Beacon exports."""
    folder = ROOT / "fixtures" / fixture
    spans = parse_traces(json.loads((folder / "input.json").read_text()))
    expected = json.loads((folder / "expected.json").read_text())
    return encode_traces(apply_snapshot(spans, expected))


def looping_run() -> dict[str, Any]:
    """The recorded Pydantic AI run with its tool call made four times, arguments included."""
    spans = parse_traces(normalised_run(LOOPED))
    recorded = parse_traces(json.loads((ROOT / "fixtures" / LOOPED / "input.json").read_text()))
    arguments = {s.span_id: s.attributes.get("gen_ai.tool.call.arguments") for s in recorded}
    spans = [
        s.with_changes(attributes={**s.attributes, "gen_ai.tool.call.arguments": value})
        if s.operation == "execute_tool" and (value := arguments[s.span_id]) is not None
        else s
        for s in spans
    ]
    return encode_traces(loop_tool(spans, 4))


def presets() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for fixture, normalised, label in PRESETS:
        meta = json.loads((ROOT / "fixtures" / fixture / "fixture.json").read_text())
        payload = (
            normalised_run(fixture)
            if normalised
            else json.loads((ROOT / "fixtures" / fixture / "input.json").read_text())
        )
        out.append(
            {
                "id": f"{fixture}{'' if normalised else '-raw'}",
                "label": label,
                "sdk": f"{meta['sdk']} {meta['version']}",
                "method": meta["method"],
                "normalised": normalised,
                "text": json.dumps(payload, indent=2),
            }
        )
    looped = {
        **out[0],
        "id": "looping",
        "label": "Run stuck in a loop",
        "made": "made from the recorded run by repeating its tool call",
        "text": json.dumps(looping_run(), indent=2),
    }
    return [out[0], looped, *out[1:]]


def _bundle() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in SOURCES:
            archive.write(ROOT / "src" / "beacon" / name, f"beacon/{name}")
    return buffer.getvalue()


def build(dist: Path) -> list[dict[str, Any]]:
    """Write the runtime, the Beacon bundle and the presets; return the presets for the page."""
    out = dist / "playground"
    runtime = out / "pyodide"
    runtime.mkdir(parents=True, exist_ok=True)
    for name in [*RUNTIME_FILES, *wheel_files()]:
        shutil.copy(_runtime() / name, runtime / name)
    (out / "beacon.zip").write_bytes(_bundle())
    examples = presets()
    (out / "presets.json").write_text(json.dumps(examples))
    return examples


def first_result(examples: list[dict[str, Any]]) -> str:
    """The first preset's report, computed now so the page shows a result before Python loads."""
    return inspect(examples[0]["text"])
