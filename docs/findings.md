# Why a run went wrong

`beacon serve` checks every agent run once it has finished and writes what it finds to Loki, one line per finding. It reads span names, numbers and errors, so it works with message capture off.

| Finding | When | Setting | Default |
|---|---|---|---|
| `repeated_tool_call` | one run calls the same tool with the same arguments this many times | `BEACON_RULE_REPEATED_CALLS` | 3 |
| `repeated_tool_failure` | the same tool fails this many times in a row | `BEACON_RULE_FAILURES_IN_A_ROW` | 3 |
| `cost_budget` | a run costs more than this, sub-agents included | `BEACON_RULE_COST_BUDGET_USD` | 1.0 |
| `step_budget` | one agent makes more model and tool calls than this | `BEACON_RULE_MAX_STEPS` | 50 |
| `context_limit` | one model call fills more than this share of the model's context window | `BEACON_RULE_CONTEXT_SHARE` | 0.8 |
| `no_answer` | the run ended on an error, a tool call or the token limit | | |

The defaults are starting points. Set the budgets to what your agent should need.

```logql
{service_name="beacon-findings"} | rule="repeated_tool_call"
```

Each line has `trace_id`, `span_id`, `conversation_id`, `agent` and `rule` as structured metadata, and a title and an explanation in its body.

Good to know:

- A run is checked after 10 seconds without new spans. If its outermost span never arrives, `no_answer` waits 5 minutes before it is reported.
- The collector compares tool arguments by a hash, salted with the trace id. The hash goes to `beacon serve` only and is not stored. SDKs that do not send tool arguments get no `repeated_tool_call`.
- Models whose context window Beacon does not know get no `context_limit`, and models without a price no `cost_budget`.
- Runs still open when `beacon serve` crashes are not checked. A normal stop checks them first.

## Alerts

[`ops/grafana/alerts.yaml`](../ops/grafana/alerts.yaml) holds three Grafana alert rules. The compose stack loads
them; for your own Grafana see [the install guide](install.md#5-add-the-alert-rules).

| Alert | Fires when | Per |
|---|---|---|
| Agent runs are failing | more than 20% of at least 5 runs failed in 15 minutes | agent |
| Agent runs are expensive | a run cost more than 1 USD on average over the last hour | service |
| An agent is stuck in a loop | `beacon serve` found a repeated tool call in the last 15 minutes | agent |

Each alert carries a `conversations` link to the runs behind it. The thresholds are the `params` in
that file. Beacon adds no contact point: an alert goes where your Grafana's notification policy
sends it, and nowhere if you have set up none.

## Turn a failed run into a test

```sh
beacon export-test <trace id> --out tests/agent
```

This writes two files: the run as JSON, and a pytest file for [`agent-trajectory-evals`](https://github.com/issamYahiaoui/agent-trajectory-evals) with one test per finding. The tests fail on the recorded run. Record your fixed agent over the JSON file and they pass.

- It reads the run from `BEACON_TEMPO_URL` and its messages from `BEACON_LOKI_URL`, and applies the same `BEACON_RULE_*` settings. The tests about repeated calls need message capture.
- API keys, tokens, passwords and email addresses in common formats are replaced by `[redacted]`. Add your own patterns with `--redact '<regex>'`. No list of patterns catches everything: read both files before you commit them.
- If the run went through [Tape](https://github.com/issamYahiaoui/llm-replay-proxy), your agent can run again without a provider: [example](../examples/tape-replay).
- A run without findings gets a test for each tool that failed. If nothing failed, nothing is written.
