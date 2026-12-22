"""Generate Beacon's Grafana dashboards (ops/grafana/dashboards/*.json).

Every query uses only GenAI semantic-convention names (gen_ai_*) or Beacon's documented
extensions (beacon_*), never an SDK's own names. Run `python ops/grafana/generate.py`; CI fails
when the committed JSON differs from what this script produces.
"""

import json
import sys
from pathlib import Path
from typing import Any

OUT = Path(__file__).parent / "dashboards"
PROM = {"type": "prometheus", "uid": "prometheus"}
TEMPO = {"type": "tempo", "uid": "tempo"}
LOKI = {"type": "loki", "uid": "loki"}
FILTER = 'service_name=~"$service", beacon_source=~"$source"'
RATE = "$__rate_interval"

type Json = dict[str, Any]


def target(expr: str, legend: str = "", ref: str = "A", instant: bool = False) -> Json:
    return {
        "datasource": PROM,
        "expr": expr,
        "legendFormat": legend,
        "refId": ref,
        "range": not instant,
        "instant": instant,
    }


def grid(x: int, y: int, w: int, h: int) -> Json:
    return {"x": x, "y": y, "w": w, "h": h}


def stat(title: str, expr: str, unit: str, pos: Json, description: str, decimals: int | None = None) -> Json:
    defaults: Json = {
        "unit": unit,
        "color": {"mode": "thresholds"},
        "thresholds": {"mode": "absolute", "steps": [{"color": "text", "value": None}]},
    }
    if decimals is not None:
        defaults["decimals"] = decimals
    return {
        "type": "stat",
        "title": title,
        "description": description,
        "gridPos": pos,
        "datasource": PROM,
        "targets": [target(expr, instant=True)],
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "colorMode": "none",
            "graphMode": "none",
            "textMode": "value",
        },
    }


def series(
    title: str,
    targets: list[Json],
    unit: str,
    pos: Json,
    description: str,
    stack: bool = False,
    draw: str = "line",
) -> Json:
    custom: Json = {
        "drawStyle": draw,
        "lineWidth": 2,
        "fillOpacity": 10 if not stack else 60,
        "showPoints": "never",
        "spanNulls": True,
        "stacking": {"mode": "normal" if stack else "none", "group": "A"},
    }
    return {
        "type": "timeseries",
        "title": title,
        "description": description,
        "gridPos": pos,
        "datasource": PROM,
        "targets": targets,
        "fieldConfig": {"defaults": {"unit": unit, "custom": custom}, "overrides": []},
        "options": {
            "legend": {"displayMode": "table", "placement": "right", "calcs": ["mean", "max"]},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
    }


def row(title: str, y: int) -> Json:
    return {"type": "row", "title": title, "collapsed": False, "gridPos": grid(0, y, 24, 1), "panels": []}


def quantile(q: float, metric: str, by: str, extra: str = "") -> str:
    sel = f"{{{FILTER}{extra}}}"
    return f"histogram_quantile({q}, sum by (le, {by}) (rate({metric}_bucket{sel}[{RATE}])))"


def variable(name: str, label: str, query: str) -> Json:
    return {
        "name": name,
        "label": label,
        "type": "query",
        "datasource": PROM,
        "query": {"query": query, "refId": "v"},
        "definition": query,
        "includeAll": True,
        "multi": True,
        "allValue": ".*",
        "current": {"text": "All", "value": "$__all"},
        "refresh": 2,
        "sort": 1,
    }


def dashboard(
    uid: str,
    title: str,
    description: str,
    panels: list[Json],
    variables: list[Json],
    time_from: str = "now-30m",
) -> Json:
    for i, panel in enumerate(panels, start=1):
        panel["id"] = i
    return {
        "uid": uid,
        "title": title,
        "description": description,
        "tags": ["beacon", "gen_ai", "agents"],
        "timezone": "browser",
        "schemaVersion": 41,
        "version": 1,
        "editable": True,
        "graphTooltip": 1,
        "refresh": "10s",
        "time": {"from": time_from, "to": "now"},
        "templating": {"list": variables},
        "annotations": {"list": []},
        "links": [{"title": "Beacon", "type": "dashboards", "tags": ["beacon"], "asDropdown": True}],
        "panels": panels,
    }


COMMON_VARS = [
    variable(
        "service", "Service", "label_values(gen_ai_client_operation_duration_seconds_count, service_name)"
    ),
    variable("source", "SDK", "label_values(gen_ai_client_operation_duration_seconds_count, beacon_source)"),
]


def overview() -> Json:
    f = f"{{{FILTER}}}"
    failed = f'{{{FILTER}, error_type!=""}}'
    tool_errors = f"sum(increase(gen_ai_execute_tool_duration_seconds_count{failed}[$__range]))"
    tool_calls = f"sum(increase(gen_ai_execute_tool_duration_seconds_count{f}[$__range]))"
    panels: list[Json] = [
        stat(
            "Agent runs",
            f"sum(increase(gen_ai_invoke_agent_duration_seconds_count{f}[$__range]))",
            "short",
            grid(0, 0, 4, 4),
            "invoke_agent spans in the selected range",
            0,
        ),
        stat(
            "p95 run duration",
            quantile(0.95, "gen_ai_invoke_agent_duration_seconds", "le").replace(f"[{RATE}]", "[$__range]"),
            "s",
            grid(4, 0, 4, 4),
            "gen_ai.invoke_agent.duration, 95th percentile",
        ),
        stat(
            "Tokens",
            f"sum(increase(gen_ai_client_inference_usage_input_tokens_total{f}[$__range])) + "
            f"sum(increase(gen_ai_client_inference_usage_output_tokens_total{f}[$__range]))",
            "short",
            grid(8, 0, 4, 4),
            "Input plus output tokens on inference spans and Claude Code api_request events",
            0,
        ),
        stat(
            "Cost",
            f"sum(increase(beacon_gen_ai_cost_USD_total{f}[$__range]))",
            "currencyUSD",
            grid(12, 0, 4, 4),
            "From the collector's price table (collector/prices.json); Claude Code events carry their own",
            4,
        ),
        stat(
            "Tool error rate",
            f"({tool_errors} or vector(0)) / {tool_calls}",
            "percentunit",
            grid(16, 0, 4, 4),
            "Failed tool executions / tool executions",
            1,
        ),
        stat(
            "Cache hit share",
            f"sum(increase(gen_ai_client_inference_usage_cache_read_input_tokens_total{f}"
            f"[$__range])) / sum(increase(gen_ai_client_inference_usage_input_tokens_total{f}[$__range]))",
            "percentunit",
            grid(20, 0, 4, 4),
            "Input tokens served from the prompt cache",
            1,
        ),
        row("Runs", 4),
        series(
            "Agent runs per minute",
            [
                target(
                    f"sum by (gen_ai_agent_name) (rate(gen_ai_invoke_agent_duration_seconds_count{f}[{RATE}])) * 60",
                    "{{gen_ai_agent_name}}",
                )
            ],
            "short",
            grid(0, 5, 12, 8),
            "gen_ai.invoke_agent.duration count, per agent",
        ),
        series(
            "Run duration",
            [
                target(quantile(0.5, "gen_ai_invoke_agent_duration_seconds", "le"), "p50", "A"),
                target(quantile(0.95, "gen_ai_invoke_agent_duration_seconds", "le"), "p95", "B"),
            ],
            "s",
            grid(12, 5, 12, 8),
            "gen_ai.invoke_agent.duration",
        ),
        row("Models", 13),
        series(
            "Tokens per minute by model",
            [
                target(
                    f"sum by (gen_ai_request_model) (rate(gen_ai_client_inference_usage_input_tokens_total{f}"
                    f"[{RATE}])) * 60",
                    "input {{gen_ai_request_model}}",
                    "A",
                ),
                target(
                    f"sum by (gen_ai_request_model) (rate(gen_ai_client_inference_usage_output_tokens_total{f}"
                    f"[{RATE}])) * 60",
                    "output {{gen_ai_request_model}}",
                    "B",
                ),
                target(
                    f"sum by (gen_ai_request_model) (rate("
                    f"gen_ai_client_inference_usage_cache_read_input_tokens_total{f}[{RATE}])) * 60",
                    "cached {{gen_ai_request_model}}",
                    "C",
                ),
            ],
            "short",
            grid(0, 14, 12, 8),
            "gen_ai.client.inference.usage.* counters",
        ),
        series(
            "Cost per hour by model",
            [
                target(
                    f"sum by (gen_ai_request_model) (rate(beacon_gen_ai_cost_USD_total{f}[{RATE}])) * 3600",
                    "{{gen_ai_request_model}}",
                )
            ],
            "currencyUSD",
            grid(12, 14, 12, 8),
            "beacon.gen_ai.cost",
            stack=True,
        ),
        series(
            "Inference latency p95 by model",
            [
                target(
                    quantile(0.95, "gen_ai_client_operation_duration_seconds", "gen_ai_request_model"),
                    "{{gen_ai_request_model}}",
                )
            ],
            "s",
            grid(0, 22, 12, 8),
            "gen_ai.client.operation.duration",
        ),
        series(
            "Time to first chunk p95 by model",
            [
                target(
                    quantile(
                        0.95, "gen_ai_client_inference_time_to_first_chunk_seconds", "gen_ai_request_model"
                    ),
                    "{{gen_ai_request_model}}",
                )
            ],
            "s",
            grid(12, 22, 12, 8),
            "gen_ai.client.inference.time_to_first_chunk, from gen_ai.response.time_to_first_chunk",
        ),
        row("Tools", 30),
        series(
            "Tool error rate by SDK",
            [
                target(
                    f"(sum by (beacon_source) (rate(gen_ai_execute_tool_duration_seconds_count{failed}[{RATE}])) or "
                    f"0 * sum by (beacon_source) (rate(gen_ai_execute_tool_duration_seconds_count{f}[{RATE}]))) / "
                    f"sum by (beacon_source) (rate(gen_ai_execute_tool_duration_seconds_count{f}[{RATE}]))",
                    "{{beacon_source}}",
                )
            ],
            "percentunit",
            grid(0, 31, 12, 8),
            "Failed / all tool executions",
        ),
        series(
            "Tool calls per minute",
            [
                target(
                    f"sum by (gen_ai_tool_name) (rate(gen_ai_execute_tool_duration_seconds_count{f}[{RATE}])) * 60",
                    "{{gen_ai_tool_name}}",
                )
            ],
            "short",
            grid(12, 31, 12, 8),
            "gen_ai.execute_tool.duration count",
        ),
        {
            "type": "table",
            "title": "Recent agent runs",
            "gridPos": grid(0, 39, 24, 10),
            "datasource": TEMPO,
            "description": "invoke_agent spans in Tempo. Open a trace id in the drill-down dashboard.",
            "targets": [
                {
                    "datasource": TEMPO,
                    "refId": "A",
                    "queryType": "traceql",
                    "limit": 20,
                    "tableType": "traces",
                    "query": '{ span.gen_ai.operation.name = "invoke_agent" }',
                }
            ],
            "fieldConfig": {
                "defaults": {
                    "links": [
                        {"title": "Drill down", "url": "/d/beacon-run?var-trace_id=${__data.fields.traceID}"}
                    ]
                },
                "overrides": [],
            },
            "options": {"showHeader": True},
        },
    ]
    return dashboard(
        "beacon-overview",
        "Beacon / Agent overview",
        "Runs, latency, tokens, cost and tool errors for agents on any SDK, from GenAI names only.",
        panels,
        COMMON_VARS,
    )


def drilldown() -> Json:
    trace_var = {
        "name": "trace_id",
        "label": "Trace id",
        "type": "textbox",
        "query": "",
        "current": {"text": "", "value": ""},
    }
    agent_var = {
        "name": "agent",
        "label": "Agent",
        "type": "textbox",
        "query": ".*",
        "current": {"text": ".*", "value": ".*"},
    }
    panels: list[Json] = [
        {
            "type": "table",
            "title": "Agent runs (click a trace id)",
            "gridPos": grid(0, 0, 10, 22),
            "datasource": TEMPO,
            "description": "invoke_agent spans whose gen_ai.agent.name matches $agent",
            "targets": [
                {
                    "datasource": TEMPO,
                    "refId": "A",
                    "queryType": "traceql",
                    "limit": 50,
                    "tableType": "traces",
                    "query": '{ span.gen_ai.operation.name = "invoke_agent" && span.gen_ai.agent.name =~ "$agent" }',
                }
            ],
            "fieldConfig": {
                "defaults": {
                    "links": [
                        {
                            "title": "Show this run",
                            "url": "/d/beacon-run?var-trace_id=${__data.fields.traceID}&var-agent=$agent",
                        }
                    ]
                },
                "overrides": [],
            },
        },
        {
            "type": "traces",
            "title": "Run $trace_id",
            "gridPos": grid(10, 0, 14, 22),
            "datasource": TEMPO,
            "description": "The whole run: invoke_agent > chat {model} / execute_tool {tool}",
            "targets": [{"datasource": TEMPO, "refId": "A", "queryType": "traceql", "query": "$trace_id"}],
        },
        {
            "type": "table",
            "title": "Inference calls in this run",
            "gridPos": grid(0, 22, 24, 9),
            "datasource": TEMPO,
            "description": "Inference spans (chat, generate_content, text_completion) with their GenAI attributes",
            "targets": [
                {
                    "datasource": TEMPO,
                    "refId": "A",
                    "queryType": "traceql",
                    "tableType": "spans",
                    "limit": 100,
                    "spss": 100,
                    "query": '{ trace:id = "$trace_id" && span.gen_ai.operation.name =~ "chat|generate_content|text_completion" } | select('
                    "span.gen_ai.request.model, span.gen_ai.usage.input_tokens, "
                    "span.gen_ai.usage.output_tokens, span.gen_ai.usage.cache_read.input_tokens, "
                    "span.beacon.cost.usd, span.error.type)",
                }
            ],
        },
        {
            "type": "logs",
            "title": "Logs and evaluation events for this run",
            "gridPos": grid(0, 31, 24, 9),
            "datasource": LOKI,
            "description": "Structured logs carrying the trace id, including gen_ai.evaluation.result",
            # Links here carry ids from a Tempo search, which drops leading zeros. Loki keeps them, hence 0*.
            "targets": [
                {"datasource": LOKI, "refId": "A", "expr": '{service_name=~".+"} | trace_id =~ "0*$trace_id"'}
            ],
            "options": {"showTime": True, "wrapLogMessage": True, "enableLogDetails": True},
        },
    ]
    return dashboard(
        "beacon-run",
        "Beacon / Run drill-down",
        "One agent run end to end: spans, inference calls, logs and evaluation scores.",
        panels,
        [agent_var, trace_var],
        time_from="now-1h",
    )


def evals() -> Json:
    by = "gen_ai_evaluation_name, vcs_ref_head_revision"
    ev_filter = '{gen_ai_evaluation_name=~"$evaluation"}'
    mean = (
        f"sum by ({by}) (increase(beacon_evaluation_score_sum{ev_filter}[$window])) / "
        f"sum by ({by}) (increase(beacon_evaluation_score_count{ev_filter}[$window]))"
    )
    window = {
        "name": "window",
        "label": "Window",
        "type": "interval",
        "query": "5m,15m,1h,6h,1d",
        "current": {"text": "15m", "value": "15m"},
    }
    evaluation = variable(
        "evaluation", "Evaluation", "label_values(beacon_evaluation_score_count, gen_ai_evaluation_name)"
    )
    panels: list[Json] = [
        series(
            "Mean score by commit",
            [target(mean, "{{gen_ai_evaluation_name}} @ {{vcs_ref_head_revision}}")],
            "percentunit",
            grid(0, 0, 24, 10),
            "gen_ai.evaluation.result score.value averaged per evaluation and git commit",
        ),
        {
            "type": "bargauge",
            "title": "Latest mean score per commit",
            "gridPos": grid(0, 10, 12, 10),
            "datasource": PROM,
            "description": "Mean over the window, newest data per commit",
            "targets": [
                target(
                    mean.replace("$window", "$__range"),
                    "{{vcs_ref_head_revision}} {{gen_ai_evaluation_name}}",
                    instant=True,
                )
            ],
            "fieldConfig": {
                "defaults": {
                    "unit": "percentunit",
                    "min": 0,
                    "max": 1,
                    "thresholds": {
                        "mode": "absolute",
                        "steps": [
                            {"color": "red", "value": None},
                            {"color": "orange", "value": 0.7},
                            {"color": "green", "value": 0.85},
                        ],
                    },
                },
                "overrides": [],
            },
            "options": {
                "orientation": "horizontal",
                "displayMode": "gradient",
                "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            },
        },
        series(
            "Evaluations per minute",
            [
                target(
                    f"sum by (gen_ai_evaluation_name) (rate(beacon_evaluation_score_count{ev_filter}[{RATE}])) * 60",
                    "{{gen_ai_evaluation_name}}",
                )
            ],
            "short",
            grid(12, 10, 12, 10),
            "gen_ai.evaluation.result events",
        ),
        {
            "type": "logs",
            "title": "Evaluation events",
            "gridPos": grid(0, 20, 24, 10),
            "datasource": LOKI,
            "description": "Raw gen_ai.evaluation.result events; each carries the trace and span it scored",
            "targets": [
                {
                    "datasource": LOKI,
                    "refId": "A",
                    "expr": '{service_name=~".+"} | gen_ai_evaluation_name =~ "$evaluation"',
                }
            ],
            "options": {"showTime": True, "enableLogDetails": True},
        },
    ]
    return dashboard(
        "beacon-evals",
        "Beacon / Evaluation scores",
        "gen_ai.evaluation.result scores over time, split by git commit.",
        panels,
        [evaluation, window],
        time_from="now-3h",
    )


def voice() -> Json:
    stages = [
        ("stt", "Speech to text"),
        ("eou", "End of turn"),
        ("llm", "LLM first token"),
        ("tts", "TTS first byte"),
        ("turn", "User stop to agent speech"),
    ]
    fw = '{beacon_voice_framework=~"$framework"}'
    framework = {
        **variable(
            "framework",
            "Framework",
            "label_values(beacon_voice_turn_latency_seconds_count, beacon_voice_framework)",
        )
    }

    def q(stage: str, p: float, by: str = "beacon_voice_framework") -> str:
        return (
            f"histogram_quantile({p}, sum by (le, {by}) "
            f"(rate(beacon_voice_{stage}_latency_seconds_bucket{fw}[{RATE}])))"
        )

    panels: list[Json] = [
        stat(
            f"p50 {label.lower()}",
            q(stage, 0.5, "le").replace(f"[{RATE}]", "[$__range]"),
            "s",
            grid(i * 5 if i < 4 else 20, 0, 5 if i < 4 else 4, 4),
            f"beacon.voice.{stage}.latency, median",
        )
        for i, (stage, label) in enumerate(stages)
    ]
    panels.append(
        series(
            "Stage latency p50 (stacked)",
            [
                target(q(stage, 0.5), f"{stage} {{{{beacon_voice_framework}}}}", chr(65 + i))
                for i, (stage, _) in enumerate(stages[:4])
            ],
            "s",
            grid(0, 4, 12, 10),
            "Median of each stage before the agent speaks",
            stack=True,
            draw="bars",
        )
    )
    panels.append(
        series(
            "Turn latency p50 / p95",
            [
                target(q("turn", 0.5), "p50 {{beacon_voice_framework}}", "A"),
                target(q("turn", 0.95), "p95 {{beacon_voice_framework}}", "B"),
            ],
            "s",
            grid(12, 4, 12, 10),
            "beacon.voice.turn.latency: user stops speaking to agent starts speaking",
        )
    )
    panels.extend(
        series(
            f"{label} p95",
            [target(q(stage, 0.95), "{{beacon_voice_framework}}")],
            "s",
            grid((i % 2) * 12, 14 + (i // 2) * 8, 12, 8),
            f"beacon.voice.{stage}.latency, 95th percentile",
        )
        for i, (stage, label) in enumerate(stages[:4])
    )
    return dashboard(
        "beacon-voice",
        "Beacon / Voice stage latency",
        "Where a voice turn's time goes, for LiveKit Agents and Pipecat.",
        panels,
        [framework],
    )


DASHBOARDS = {
    "agent-overview": overview,
    "run-drilldown": drilldown,
    "eval-scores": evals,
    "voice-latency": voice,
}


def render() -> dict[str, str]:
    return {f"{name}.json": json.dumps(build(), indent=2) + "\n" for name, build in DASHBOARDS.items()}


def main(check: bool) -> int:
    stale: list[str] = []
    for filename, content in render().items():
        path = OUT / filename
        if check:
            if not path.exists() or path.read_text() != content:
                stale.append(filename)
        else:
            path.write_text(content)
    if stale:
        print("dashboards out of date, run `make dashboards`: " + ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main("--check" in sys.argv))
