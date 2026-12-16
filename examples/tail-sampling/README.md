# Tail sampling after Beacon

Beacon derives its metrics (runs, latency, tokens, cost, tool error rate) from the spans it
receives. Sample traces before Beacon and every one of those numbers drops with the sample rate.
This example keeps the metrics exact and still stores only some traces: Beacon sees every span,
and a second collector samples what Beacon forwards.

```mermaid
flowchart LR
  A[Your agents] -- OTLP, every span --> B[Beacon collector<br/>rules + signal_to_metrics]
  B -- every metric --> P[(Prometheus)]
  B -- every log --> L[(Loki)]
  B -- every trace --> S[Sampling collector<br/>tail_sampling]
  S -- kept traces --> T[(Tempo)]
```

## Run it

From the repository root:

```bash
docker compose -f docker-compose.yml -f examples/tail-sampling/compose.yaml up
```

Grafana is on <http://localhost:3000> as usual. The overview counts every sample run; the run
drill-down lists only the runs the sampler kept.

## What it keeps

`sampler.yaml` keeps a trace when any of these holds:

| Policy | Keeps | Setting (default) |
|---|---|---|
| `failed-runs` | any trace with a span whose status is `ERROR` | |
| `slow-runs` | traces longer than the threshold, first span start to last span end | `SAMPLER_SLOW_MS` (30000) |
| `share-of-the-rest` | a share of all traces, chosen by a hash of the trace id | `SAMPLER_PERCENT` (10) |

The sampler waits `SAMPLER_DECISION_WAIT` (10 s) after a trace's first span before deciding, so
a run longer than that is judged on the spans that have arrived by then. Raise it for long runs.

## The files

- `beacon.yaml` is an override for Beacon's collector: traces go to `sampler:4317` instead of the
  LGTM stack, and still feed `signal_to_metrics`. Logs and metrics are untouched.
- `sampler.yaml` is a complete collector config for the upstream
  `otel/opentelemetry-collector-contrib` image: OTLP in, `tail_sampling`, OTLP out.
- `compose.yaml` layers both onto Beacon's `docker-compose.yml`. It repeats the image's
  `--config` list and adds the override; a unit test keeps the two lists in step.

To use this with your own backends, run Beacon with `beacon.yaml` as an extra `--config` and
point `BEACON_SAMPLER_ENDPOINT` at your sampler, and point `SAMPLER_EXPORT_ENDPOINT` at your
Tempo or other trace store.

## Tradeoffs

- **One more hop.** Traces wait `BEACON_TRACE_WAIT` in Beacon and then `SAMPLER_DECISION_WAIT`
  in the sampler before they are stored.
- **Logs of dropped runs stay.** Loki keeps every log line, so **Logs for this span** works for
  kept runs, and a dropped run's logs are still searchable by trace id, with no trace to open.
- **One sampler per trace.** All spans of a trace must reach the same sampler. With several
  sampler replicas, put a load-balancing exporter routed by trace id in front of them.

## Tested

`tests/integration/test_tail_sampling.py` chains Beacon and this sampler as real collectors on a
Docker network, sends 30 recorded agent runs of which 4 failed, and checks that
`gen_ai.invoke_agent.duration` counts all 30 runs (and the inference histogram all 60 calls)
while the sampler keeps fewer than 30 traces, every failed run among them, each one whole.
