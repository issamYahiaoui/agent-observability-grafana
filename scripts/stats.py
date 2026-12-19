"""Generate the README "By the numbers" table from measurements, never by hand.

    python scripts/stats.py           # measure, write stats/stats.json and the README block
    python scripts/stats.py --check   # fail if the README disagrees on the stable rows

Stable rows (conformance, lines of code, test counts, dependencies) must match exactly.
Measured rows (coverage, wall time, image size, benchmark) are refreshed by CI on main.
"""

import json
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
OUT = ROOT / "stats" / "stats.json"
START, END = "<!-- STATS:START -->", "<!-- STATS:END -->"
STABLE = ("conformance", "source_lines", "test_lines", "tests", "runtime_dependencies")


def run(cmd: list[str], cwd: Path = ROOT) -> str:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode:
        raise SystemExit(f"{' '.join(cmd)} failed:\n{done.stdout[-4000:]}{done.stderr[-4000:]}")
    return done.stdout


def scc(paths: list[str]) -> dict[str, int]:
    binary = shutil.which("scc") or str(Path.home() / "go" / "bin" / "scc")
    out = json.loads(run([binary, "--format", "json", "--exclude-dir", "node_modules,.venv,dist", *paths]))
    return {row["Name"]: int(row["Code"]) for row in out}


def lines() -> tuple[dict[str, int], dict[str, int]]:
    source = scc(
        ["src", "plugin/src", "packages/nestjs/src", "collector", "ops/grafana/generate.py", "scripts"]
    )
    tests = scc(["tests", "plugin/tests", "packages/nestjs/test"])
    return source, tests


def python_tests() -> dict[str, Any]:
    started = time.monotonic()
    out = run(
        [
            str(ROOT / ".venv/bin/pytest"),
            "-q",
            "--cov",
            "--cov-report=json:stats/coverage.json",
            "-p",
            "no:cacheprovider",
        ]
    )
    wall = time.monotonic() - started
    passed = int(re.search(r"(\d+) passed", out).group(1))  # type: ignore[union-attr]
    coverage = json.loads((ROOT / "stats/coverage.json").read_text())["totals"]["percent_covered"]
    (ROOT / "stats/coverage.json").unlink()
    return {"count": passed, "coverage_pct": round(coverage, 1), "wall_s": round(wall, 1)}


def node_tests() -> dict[str, Any]:
    started = time.monotonic()
    out = run(["npx", "vitest", "run"], cwd=ROOT / "packages/nestjs")
    wall = time.monotonic() - started
    count = int(re.search(r"Tests\s+(\d+) passed", re.sub(r"\x1b\[[0-9;]*m", "", out)).group(1))  # type: ignore[union-attr]
    return {"count": count, "wall_s": round(wall, 1)}


def runtime_dependencies() -> dict[str, int]:
    py = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    node = json.loads((ROOT / "packages/nestjs/package.json").read_text()).get("dependencies", {})
    return {"python": len(py), "nestjs": len(node)}


def image_sizes() -> dict[str, float | None]:
    sizes: dict[str, float | None] = {}
    for name in ("beacon:local", "beacon-collector:local"):
        done = subprocess.run(
            ["docker", "image", "inspect", name, "--format", "{{.Size}}"],
            capture_output=True,
            text=True,
            check=False,
        )
        sizes[name] = round(int(done.stdout) / 1e6, 1) if done.returncode == 0 else None
    return sizes


def conformance() -> dict[str, Any]:
    fixtures = sorted(p for p in (ROOT / "fixtures").iterdir() if (p / "fixture.json").exists())
    methods = [json.loads((p / "fixture.json").read_text())["method"] for p in fixtures]
    summary_path = ROOT / "stats" / "conformance.json"
    run([str(ROOT / ".venv/bin/beacon"), "conformance", "--json", str(summary_path)])
    summary = json.loads(summary_path.read_text())
    return {
        "passed": summary["passed"],
        "total": summary["total"],
        "recorded": methods.count("recorded"),
        "synthesised": methods.count("synthesised"),
        "semconv": summary["semconv"],
    }


def _without_samples(bench: dict[str, Any]) -> dict[str, Any]:
    kept = {k: v for k, v in bench.items() if k != "raw_s"}
    return {
        k: _without_samples(cast("dict[str, Any]", v)) if isinstance(v, dict) else v for k, v in kept.items()
    }


def measure() -> dict[str, Any]:
    source, tests = lines()
    bench_path = ROOT / "bench" / "results.json"
    bench = json.loads(bench_path.read_text()) if bench_path.exists() else None
    return {
        "conformance": conformance(),
        "source_lines": source,
        "test_lines": tests,
        "tests": {"python": python_tests(), "nestjs": node_tests()},
        "runtime_dependencies": runtime_dependencies(),
        "images_mb": image_sizes(),
        "bench": None if bench is None else _without_samples(bench),
    }


def _langs(counts: dict[str, int]) -> str:
    return ", ".join(f"{lang} {n:,}" for lang, n in sorted(counts.items(), key=lambda kv: -kv[1]))


def _provenance(c: dict[str, Any]) -> str:
    if not c["synthesised"]:
        return "all recorded from the real SDKs"
    return f"{c['recorded']} recorded, {c['synthesised']} synthesised"


def table(s: dict[str, Any]) -> str:
    c, t, d, b = s["conformance"], s["tests"], s["runtime_dependencies"], s["bench"]
    images = (
        ", ".join(f"`{k.split(':')[0]}` {v} MB" for k, v in s["images_mb"].items() if v) or "measured in CI"
    )
    rows = [
        (
            "SDK fixtures passing conformance",
            f"**{c['passed']} of {c['total']}** ({_provenance(c)}), GenAI conventions {c['semconv']}",
            "`make conformance`",
        ),
    ]
    if b:
        rows.append(
            (
                "Collector overhead per span",
                f"**p50 {b['overhead_us_per_span']['p50']} µs**, p95 {b['overhead_us_per_span']['p95']} µs "
                f"({b['spans_per_batch']} spans per batch, {b['runs']} runs after {b['warmup']} warm-up; "
                f"{b['machine']}; commit `{b['commit']}`, {b['date']})",
                "`make bench`, raw: `bench/results.json`",
            )
        )
    if b and (serve := b.get("serve")):
        rows.append(
            (
                "`beacon serve` per span",
                f"**p50 {serve['us_per_span']['p50']} µs**, p95 {serve['us_per_span']['p95']} µs to read "
                f"messages, {serve['rules_us_per_span']} µs for the failure rules "
                f"({serve['spans_per_batch']} spans per batch, capture on, Loki not included; same machine)",
                "`make bench`",
            )
        )
    rows += [
        (
            "Source lines",
            _langs(s["source_lines"]),
            "`scc` over src, collector, plugin/src, packages/nestjs/src, ops, scripts",
        ),
        ("Test lines", _langs(s["test_lines"]), "`scc` over tests, plugin/tests, packages/nestjs/test"),
        (
            "Tests",
            f"{t['python']['count']} Python ({t['python']['coverage_pct']}% line coverage, "
            f"{t['python']['wall_s']} s) + {t['nestjs']['count']} NestJS ({t['nestjs']['wall_s']} s)",
            "`pytest --cov`, `vitest run`",
        ),
        (
            "Runtime dependencies",
            f"{d['python']} Python, {d['nestjs']} NestJS helper",
            "direct, from the manifests",
        ),
        ("Images", images, "`docker image inspect` after `docker compose build`"),
    ]
    body = "\n".join(f"| {a} | {v} | {how} |" for a, v, how in rows)
    return f"{START}\n| | Value | How it was measured |\n|---|---|---|\n{body}\n{END}"


def replace_block(text: str, block: str) -> str:
    return re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: block, text, flags=re.S)


def main(check: bool) -> int:
    stats = measure()
    if check:
        committed = json.loads(OUT.read_text())
        stale = [k for k in STABLE if _stable(committed.get(k)) != _stable(stats[k])]
        if stale:
            print(f"README numbers out of date ({', '.join(stale)}): run `make stats` and commit")
            print(json.dumps({k: stats[k] for k in stale}))
            return 1
        print("README numbers match")
        return 0
    if stats["images_mb"] and not any(stats["images_mb"].values()) and OUT.exists():
        stats["images_mb"] = json.loads(OUT.read_text()).get("images_mb", stats["images_mb"])
    OUT.write_text(json.dumps(stats, indent=2) + "\n")
    README.write_text(replace_block(README.read_text(), table(stats)))
    print(table(stats))
    return 0


def _stable(value: Any) -> Any:
    """Drop measured fields (timings, coverage) from the stable comparison."""
    if isinstance(value, dict):
        mapping: dict[str, Any] = value  # pyright: ignore[reportUnknownVariableType]
        return {k: _stable(v) for k, v in mapping.items() if k not in {"wall_s", "coverage_pct"}}
    return value


if __name__ == "__main__":
    raise SystemExit(main("--check" in sys.argv))
