"""beacon: conformance, sample data, evaluation replay, price rules and benchmark from the command line."""

import argparse
import json
import platform
import random
import subprocess
import sys
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from beacon.adapters.collector import REPO_ROOT, CollectorNormaliser
from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.otlp_http import OtlpHttpSink
from beacon.adapters.otlp_json import encode_traces
from beacon.adapters.price_file import load_price_table
from beacon.adapters.scorers import RuleScorer, TrailScorer
from beacon.adapters.tempo import TempoTraceSource
from beacon.application.bench import run_bench
from beacon.application.conformance import ConformanceOutcome, RunConformance
from beacon.application.ports import Scorer
from beacon.application.replay import ReplayEvaluations
from beacon.application.sample_data import GenerateSampleData
from beacon.config import Settings
from beacon.domain.conventions import SEMCONV_REPOSITORY, SEMCONV_VERSION
from beacon.domain.pricing import render_cost_rules
from beacon.domain.sample import replay_trace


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


def _scorer(spec: str) -> Scorer:
    return RuleScorer() if spec == "rule" else TrailScorer(spec)


def cmd_replay(args: argparse.Namespace, settings: Settings) -> int:
    use_case = ReplayEvaluations(
        TempoTraceSource(str(settings.tempo_url)),
        _scorer(settings.scorer),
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


def _git_commit() -> str:
    done = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "unknown"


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
        "clock": "time.perf_counter around each OTLP/HTTP request",
        "raw_s": {"rules": result.rules_s, "passthrough": result.passthrough_s},
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "raw_s"}, indent=2))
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.fn(args, Settings()))


if __name__ == "__main__":
    raise SystemExit(main())
