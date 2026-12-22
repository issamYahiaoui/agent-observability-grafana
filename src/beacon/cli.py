"""beacon: conformance, sample data, evaluation replay, price rules and benchmark from the command line."""

import argparse
import json
import platform
import random
import re
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import httpx

from beacon.adapters.collector import REPO_ROOT, CollectorNormaliser
from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.loki import LokiLogStore, loki_store
from beacon.adapters.otlp_http import OtlpHttpSink
from beacon.adapters.otlp_json import encode_traces
from beacon.adapters.price_file import load_price_table
from beacon.adapters.scorers import (
    RuleScorer,
    TrailChecks,
    TrailScorer,
    TrajassertScorer,
    trajassert_installed,
)
from beacon.adapters.tempo import TempoTraceSource
from beacon.application.bench import run_bench
from beacon.application.conformance import ConformanceOutcome, RunConformance
from beacon.application.ports import LogStoreError, Scorer
from beacon.application.replay import ReplayEvaluations
from beacon.application.sample_data import GenerateSampleData
from beacon.config import LokiSettings, RuleSettings, ServeSettings, Settings
from beacon.domain.conventions import OPERATIONS, SEMCONV_REPOSITORY, SEMCONV_VERSION
from beacon.domain.drift import compare, render_markdown, render_text, used_names
from beacon.domain.pricing import render_cost_rules
from beacon.domain.redaction import InvalidRedactionPatternError, Redactor
from beacon.domain.run_export import ExportError, export_run
from beacon.domain.sample import replay_trace
from beacon.domain.stats import percentile


def _print_outcome(outcome: ConformanceOutcome) -> None:
    meta = outcome.fixture.meta
    mark = "PASS" if outcome.passed else "FAIL"
    print(f"{mark}  {outcome.fixture.name:18} {meta.sdk} {meta.version} ({meta.method})")
    for v in outcome.report.violations:
        print(f"        {v.span_name}: {v.rule}: {v.detail}")
    for op in sorted(outcome.report.missing_operations):
        print(f"        no {op} span after normalisation")
    if outcome.report.passed and not outcome.matches_golden:
        print("        output differs from expected.json (run with --update after reviewing)")


def cmd_conformance(args: argparse.Namespace, settings: Settings) -> int:
    print(f"GenAI semantic conventions: {SEMCONV_REPOSITORY} {SEMCONV_VERSION}")
    with CollectorNormaliser() as collector:
        outcomes = RunConformance(collector, FixtureDirectory(settings.fixtures_dir)).run(
            update=args.update, on_result=_print_outcome
        )
    passed = sum(o.passed for o in outcomes)
    print(f"{passed} of {len(outcomes)} SDK fixtures conform")
    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {
                    "semconv": SEMCONV_VERSION,
                    "passed": passed,
                    "total": len(outcomes),
                    "fixtures": {o.fixture.name: o.passed for o in outcomes},
                },
                indent=2,
            )
            + "\n"
        )
    return 0 if passed == len(outcomes) else 1


def cmd_sample_data(args: argparse.Namespace, settings: Settings) -> int:
    sink = OtlpHttpSink(str(settings.otlp_endpoint))
    generator = GenerateSampleData(
        FixtureDirectory(settings.fixtures_dir), sink, time.time_ns, random.Random(args.seed)
    )
    while True:
        try:
            result = generator.tick(settings.sample_runs_per_fixture)
            print(
                f"sent {result.traces} traces, {result.spans} spans, {result.evaluations} evaluations",
                flush=True,
            )
        except Exception as exc:  # the stack may still be starting; keep trying
            print(f"send failed: {exc}", file=sys.stderr, flush=True)
            if args.once:
                return 1
        if args.once:
            return 0
        time.sleep(settings.sample_interval_s)


def select_scorer(settings: Settings) -> tuple[str, Scorer]:
    """The scorer `BEACON_SCORER` names; `auto` uses trajassert when it is installed."""
    spec = settings.scorer
    if spec == "auto":
        spec = "trail" if trajassert_installed() else "rule"
    if spec == "rule":
        return "rule", RuleScorer()
    if spec == "trail":
        checks = TrailChecks(
            max_steps=settings.trail_max_steps,
            cost_under_usd=settings.trail_cost_under_usd,
            input_tokens_under=settings.trail_input_tokens_under,
            output_tokens_under=settings.trail_output_tokens_under,
            step_ms_under=settings.trail_step_ms_under,
        )
        return "trajassert", TrajassertScorer(checks)
    return spec, TrailScorer(spec)


def cmd_replay(args: argparse.Namespace, settings: Settings) -> int:
    scorer_name, scorer = select_scorer(settings)
    print(f"scoring with {scorer_name}")
    use_case = ReplayEvaluations(
        TempoTraceSource(str(settings.tempo_url)),
        scorer,
        OtlpHttpSink(str(settings.otlp_endpoint)),
        settings.git_commit,
        time.time_ns,
    )
    summary = use_case.run(since_s=args.since, limit=args.limit)
    print(
        f"found {summary.runs_found} traces, scored {summary.runs_scored} agent runs, "
        f"wrote {summary.evaluations} gen_ai.evaluation.result events (commit {settings.git_commit})"
    )
    return 0


PRICES = REPO_ROOT / "collector" / "prices.json"
COST_RULES = REPO_ROOT / "collector" / "rules" / "cost.yaml"


def cmd_prices(args: argparse.Namespace, settings: Settings) -> int:
    rules = render_cost_rules(load_price_table(Path(args.prices)))
    out = Path(args.out)
    if args.check:
        if not out.exists() or out.read_text() != rules:
            print(f"{out} is out of date with {args.prices}; run `make prices`")
            return 1
        print(f"{out} matches {args.prices}")
        return 0
    out.write_text(rules)
    print(f"wrote {out} from {args.prices}")
    return 0


#: Files whose gen_ai names the drift check looks for: the rules and the dashboards built on them.
DRIFT_SOURCES = (
    "collector/config.yaml",
    "collector/rules/*.yaml",
    "ops/grafana/dashboards/*.json",
    "src/beacon/domain/conventions.py",
)


def drift_texts() -> list[str]:
    return [p.read_text() for pattern in DRIFT_SOURCES for p in sorted(REPO_ROOT.glob(pattern))]


def cmd_drift(args: argparse.Namespace, settings: Settings) -> int:
    # PyYAML is a development dependency; import the reader only for this maintainer command.
    from beacon.adapters.semconv_registry import RegistryError, fetch_model, load_registry  # noqa: PLC0415

    try:
        with tempfile.TemporaryDirectory(prefix="beacon-semconv-") as tmp:
            pinned_dir = args.pinned_model or fetch_model(SEMCONV_VERSION, Path(tmp) / "pinned")
            latest_dir = args.model or fetch_model(args.ref, Path(tmp) / "latest")
            pinned, latest = load_registry(Path(pinned_dir)), load_registry(Path(latest_dir))
    except RegistryError as err:
        print(f"drift check could not run: {err}", file=sys.stderr)
        return 2
    report = compare(
        used_names(drift_texts(), pinned),
        OPERATIONS,
        pinned,
        latest,
        pinned_ref=SEMCONV_VERSION,
        latest_ref=args.ref,
    )
    print(render_text(report), end="")
    if args.summary:
        with Path(args.summary).open("a") as summary:
            summary.write(render_markdown(report))
    return 1 if args.fail_on_drift and report.has_drift else 0


def cmd_serve(args: argparse.Namespace, settings: Settings) -> int:
    try:
        import uvicorn  # noqa: PLC0415  the server is an optional extra

        from beacon.serve import build_app  # noqa: PLC0415
    except ImportError:
        print("beacon serve needs its extra: pip install 'beacon-otel[serve]'", file=sys.stderr)
        return 2
    serve = ServeSettings()
    uvicorn.run(
        build_app(serve, RuleSettings()), host=serve.serve_host, port=serve.serve_port, access_log=False
    )
    return 0


def cmd_export_test(args: argparse.Namespace, settings: Settings) -> int:
    try:
        redactor = Redactor.with_patterns(args.redact)
        spans = TempoTraceSource(str(settings.tempo_url)).trace(args.trace_id)
        if not spans:
            print(f"Tempo has no trace {args.trace_id}", file=sys.stderr)
            return 1
        start, end = min(s.start_ns for s in spans), max(s.end_ns for s in spans)
        lines = loki_store(LokiSettings()).messages(args.trace_id, start, end)
        exported = export_run(spans, lines, RuleSettings().limits(), redactor, args.tapes)
    except (ExportError, InvalidRedactionPatternError, LogStoreError, httpx.HTTPError) as err:
        print(f"nothing written: {err}", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    taken = [name for name in exported.files if (args.out / name).exists()]
    if taken and not args.force:
        print(f"nothing written: {', '.join(taken)} already there, use --force", file=sys.stderr)
        return 1
    for name, text in exported.files.items():
        (args.out / name).write_text(text, encoding="utf-8")
        print(args.out / name)
    for note in exported.notes:
        print(f"note: {note}")
    print("secrets in common shapes were masked; read both files before you share them")
    return 0


def _trace_id(text: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{16,32}", text):
        raise argparse.ArgumentTypeError("a trace id is 16 to 32 hexadecimal digits")
    return text.lower().zfill(32)  # Grafana shows ids from Tempo's search without their leading zeros


def _git_commit() -> str:
    done = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "unknown"


def _bench_serve(fixtures: FixtureDirectory, copies: int, runs: int, warmup: int) -> dict[str, Any]:
    """Time `beacon serve` on spans as the collector sends them, with capture on."""
    from fastapi.testclient import TestClient  # noqa: PLC0415

    from beacon.serve import build_app  # noqa: PLC0415

    with CollectorNormaliser(env={"BEACON_CAPTURE_CONTENT": "true"}) as collector:
        ids = {s.trace_id for f in fixtures.all() for s in collector.normalise(f.payload)}
        spans = sum(len(t) for t in fixtures.traces().values())
        deadline = time.monotonic() + 30
        while len(served := collector.served_spans(ids)) < spans and time.monotonic() < deadline:
            time.sleep(0.2)
    traces = [[s for s in served if s.trace_id == i] for i in sorted(ids)]
    rng = random.Random(0)
    bodies = [
        json.dumps(
            encode_traces(
                [
                    s
                    for _ in range(copies)
                    for t in traces
                    for s in replay_trace(t, start_ns=time.time_ns(), rng=rng)
                ]
            )
        )
        for _ in range(runs + warmup)
    ]
    per_batch = copies * len(served)
    samples: list[float] = []
    headers = {"content-type": "application/json"}
    loki = httpx.MockTransport(lambda _: httpx.Response(204))
    app = build_app(
        ServeSettings(capture_content=True, serve_max_body_mb=256),
        RuleSettings(),
        LokiLogStore("http://loki", client=httpx.Client(transport=loki)),
    )
    client: Any
    with TestClient(app) as client:
        for body in bodies:
            started = time.perf_counter()
            client.post("/v1/traces", content=body, headers=headers).raise_for_status()
            samples.append(time.perf_counter() - started)
        started = time.perf_counter()
    rules_s = time.perf_counter() - started  # leaving checks every run that is still open
    kept = samples[warmup:]
    return {
        "what": "time in `beacon serve` per span with capture on; Loki not included",
        "spans_per_batch": per_batch,
        "us_per_span": {f"p{p}": round(percentile(kept, p) / per_batch * 1e6, 2) for p in (50, 95)},
        "rules_us_per_span": round(rules_s / (per_batch * len(bodies)) * 1e6, 2),
        "raw_s": kept,
    }


def cmd_bench(args: argparse.Namespace, settings: Settings) -> int:
    traces = FixtureDirectory(settings.fixtures_dir).traces()
    rng = random.Random(0)
    all_spans = [
        s
        for _ in range(args.copies)
        for trace in traces.values()
        for s in replay_trace(trace, start_ns=time.time_ns(), rng=rng)
    ]
    batch = encode_traces(all_spans)
    spans = len(all_spans)
    tests = REPO_ROOT / "tests" / "collector"
    with (
        CollectorNormaliser(overrides=(tests / "file-export.yaml", tests / "synchronous.yaml")) as rules,
        CollectorNormaliser(overrides=(tests / "file-export.yaml", tests / "passthrough.yaml")) as plain,
    ):
        result = run_bench(
            partial(rules.post, "/v1/traces"),
            partial(plain.post, "/v1/traces"),
            batch,
            spans=spans,
            runs=int(args.runs),
            warmup=int(args.warmup),
        )
    serve = _bench_serve(FixtureDirectory(settings.fixtures_dir), 4, int(args.runs), int(args.warmup))
    report: dict[str, Any] = {
        "metric": "collector overhead per span (Beacon rules vs the same collector without them)",
        "spans_per_batch": spans,
        "batch": f"every fixture, {args.copies} copies with fresh ids",
        "runs": args.runs,
        "warmup": args.warmup,
        "overhead_us_per_span": {
            "p50": round(result.overhead_us_per_span(50), 2),
            "p95": round(result.overhead_us_per_span(95), 2),
        },
        "rules_us_per_span": {
            "p50": round(result.per_span_us(result.rules_s, 50), 2),
            "p95": round(result.per_span_us(result.rules_s, 95), 2),
        },
        "passthrough_us_per_span": {
            "p50": round(result.per_span_us(result.passthrough_s, 50), 2),
            "p95": round(result.per_span_us(result.passthrough_s, 95), 2),
        },
        "machine": f"{platform.system()} {platform.machine()}, {platform.processor() or 'unknown cpu'}",
        "commit": _git_commit(),
        "date": datetime.now(UTC).date().isoformat(),
        "serve": serve,
        "clock": "time.perf_counter around each OTLP/HTTP request",
        "raw_s": {"rules": result.rules_s, "passthrough": result.passthrough_s},
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    shown = {k: v for k, v in report.items() if k != "raw_s"}
    print(json.dumps({**shown, "serve": {k: v for k, v in serve.items() if k != "raw_s"}}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="beacon", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    conf = sub.add_parser("conformance", help="run recorded SDK telemetry through the collector rules")
    conf.add_argument("--update", action="store_true", help="rewrite expected.json for conforming fixtures")
    conf.add_argument("--json", help="also write a summary to this file")
    conf.set_defaults(fn=cmd_conformance)
    sample = sub.add_parser("sample-data", help="replay fixtures as live traffic into the collector")
    sample.add_argument("--once", action="store_true")
    sample.add_argument("--seed", type=int, default=None)
    sample.set_defaults(fn=cmd_sample_data)
    replay = sub.add_parser("replay", help="score agent runs from Tempo and write gen_ai.evaluation.result")
    replay.add_argument("--since", type=int, default=3600, help="seconds to look back")
    replay.add_argument("--limit", type=int, default=50)
    replay.set_defaults(fn=cmd_replay)
    serve = sub.add_parser("serve", help="keep messages and failure findings from the collector in Loki")
    serve.set_defaults(fn=cmd_serve)
    export = sub.add_parser("export-test", help="turn a failed run into a pytest test (needs trajassert)")
    export.add_argument("trace_id", type=_trace_id)
    export.add_argument("--out", type=Path, default=Path(), help="folder for the two files")
    export.add_argument(
        "--redact", action="append", default=[], metavar="REGEX", help="also mask this; repeatable"
    )
    export.add_argument("--tapes", default="tapes", help="tape folder, for a run that went through Tape")
    export.add_argument("--force", action="store_true", help="replace files of the same name")
    export.set_defaults(fn=cmd_export_test)
    prices = sub.add_parser("prices", help="generate the collector cost rule from the price table")
    prices.add_argument("--check", action="store_true", help="fail if the rule file is out of date")
    prices.add_argument("--prices", default=str(PRICES))
    prices.add_argument("--out", default=str(COST_RULES))
    prices.set_defaults(fn=cmd_prices)
    bench = sub.add_parser("bench", help="measure collector overhead per span")
    bench.add_argument("--runs", type=int, default=30)
    bench.add_argument("--warmup", type=int, default=5)
    bench.add_argument("--copies", type=int, default=40, help="copies of the fixture set per batch")
    bench.add_argument("--out", default="bench/results.json")
    bench.set_defaults(fn=cmd_bench)
    drift = sub.add_parser(
        "drift", help="list names Beacon uses that newer GenAI conventions renamed, deprecated or removed"
    )
    drift.add_argument("--ref", default="main", help="branch or tag of the conventions to compare against")
    drift.add_argument("--model", help="use this local model/ directory instead of fetching --ref")
    drift.add_argument("--pinned-model", help="use this local model/ directory for the pinned release")
    drift.add_argument("--summary", help="append a Markdown report to this file (e.g. $GITHUB_STEP_SUMMARY)")
    drift.add_argument("--fail-on-drift", action="store_true", help="exit 1 when any name changed")
    drift.set_defaults(fn=cmd_drift)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.fn(args, Settings()))


if __name__ == "__main__":
    raise SystemExit(main())
