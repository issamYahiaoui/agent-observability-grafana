# Run Beacon on Kubernetes

The chart installs two things next to the Grafana, Tempo, Loki and Prometheus you already run: the Beacon
collector and `beacon serve`. CI installs it in a [kind](https://kind.sigs.k8s.io) cluster on every
change, beside Grafana's own chart, sends a run and opens its conversation
([`scripts/chart-test.sh`](../scripts/chart-test.sh)).

## 1. Build the image of `beacon serve`

There is no published image yet, so build it and push it to a registry your cluster can pull from:

```sh
docker build -t <registry>/beacon:<version> https://github.com/issamYahiaoui/agent-observability-grafana.git#v<version>
docker push <registry>/beacon:<version>
```

The collector needs no image of its own: the chart runs the official
`otel/opentelemetry-collector-contrib` and gives it Beacon's rules as a ConfigMap.

## 2. Install the chart

```yaml
# beacon.yaml
tempo: { otlpEndpoint: "http://tempo.monitoring:4318" }
loki: { url: "http://loki-gateway.monitoring" }
prometheus: { otlpEndpoint: "http://prometheus-server.monitoring/api/v1/otlp" }
serve: { image: "<registry>/beacon:<version>" }
grafana:
  namespace: monitoring # where your Grafana runs
  dataSources: { tempo: <uid>, loki: <uid>, prometheus: <uid> }
```

```sh
helm upgrade --install beacon --namespace agents --create-namespace -f beacon.yaml \
  https://github.com/issamYahiaoui/agent-observability-grafana/releases/latest/download/beacon-chart.tgz
```

Agents then send OTLP to `beacon-collector.agents:4317` (gRPC) or `:4318` (HTTP). What the three stores
need is in [the install guide](install.md#1-send-telemetry-through-the-collector).

Every setting is in [`values.yaml`](../charts/beacon/values.yaml). Settings of `beacon serve`, such as a
[cost limit](findings.md), go in `serve.env`. Secrets go in a Secret of yours, named in
`existingSecret`:

```sh
kubectl create secret generic beacon -n agents --from-literal=BEACON_LOKI_PASSWORD=<password>
```

`loki.tenant` is sent by both programs. If your stores need a login, the collector needs it too, for
example with the same Secret:

```yaml
collector:
  config:
    extensions:
      basicauth/loki:
        client_auth: { username: "${env:BEACON_LOKI_USERNAME}", password: "${env:BEACON_LOKI_PASSWORD}" }
    service: { extensions: [basicauth/loki] }
    exporters:
      otlp_http/loki: { auth: { authenticator: basicauth/loki } }
```

Nothing in the chart limits who can send to the two Services. Use a NetworkPolicy if your cluster is
shared. To take [agento11y uploads](../README.md#grafanas-agento11y-sdks) from outside, set
`BEACON_AGENTO11Y_TOKEN` in the Secret and publish only the path `/api/v1/generations:export` of
`beacon-serve:4320` through your Ingress. The token does not protect the other paths.

## 3. Grafana

With `grafana.enabled` (the default), the chart writes ConfigMaps for the dashboards, the alert rules and
the plugin's data sources. The sidecars of [Grafana's chart](https://github.com/grafana-community/helm-charts)
load them once you turn those on and install the plugin, which is not signed yet:
[`examples/kubernetes/grafana.yaml`](../examples/kubernetes/grafana.yaml). Without the sidecars, follow
[steps 2 to 5 of the install guide](install.md#2-install-the-plugin).

## Storage

[`loki.yaml`](../examples/kubernetes/loki.yaml) and [`tempo.yaml`](../examples/kubernetes/tempo.yaml) are
values for Grafana's charts with object storage and retention: message text 7 days, other logs 31 days,
traces 14 days.

Both were tested on 2026-12-22 against an S3-compatible store (SeaweedFS), with Loki 3.7.11 and Tempo
3.1.2 running the configuration the charts render. Only the endpoint and the keys were changed. Each wrote
its data to the bucket and read it back after a restart with an empty disk. Not tested: Amazon S3 itself,
and the deletion of old data when the retention ends.

## Size

`beacon serve` uses about one CPU core under full load, and no more. Measured with [`scripts/serve_load.py`](../scripts/serve_load.py),
which sends runs of 8 spans with 2 kB messages as fast as they are taken, for 25 seconds, to one container
limited to 512 MB (Apple M2 Pro, Docker, 2026-12-19):

| | Throughput | Most memory |
|---|---|---|
| findings only | 19,300 spans/s (87 MB/s) | 336 MB |
| with message capture | 5,300 spans/s (24 MB/s) | 202 MB |

Memory is bounded: `beacon serve` holds at most 200,000 spans of runs that have not ended, without their
text. When there are more, it drops the oldest run without checking it and logs a warning. A run is held
until 10 seconds after its last span, so spans per second times (run length in seconds + 10) should stay
below 200,000. The first row of the table went past that: 22,649 of about 60,000 runs were dropped.

With message capture, Loki gives out first. Its default limit is 4 MB/s of new text: the same load against
an unchanged Loki was refused in part, at about 1,700 spans/s. The collector retries what is refused, then
drops it; the trace store is not held up. Raise `limits_config.ingestion_rate_mb` in Loki if you need more.

The collector's cost per span is in the [README](../README.md#by-the-numbers). Its memory depends on how
much arrives in the 2 seconds it waits for a trace to be complete; at 80% of its limit it refuses new data
and the SDKs retry.

## One copy of each

The chart runs one collector and one `beacon serve`, and neither should simply be scaled up:

- The collector derives metrics and findings from whole traces, so all spans of one trace must reach the
  same copy. Several copies need a collector in front of them with the `loadbalancing` exporter and
  `routing_key: traceID`. Beacon does not set that up, and it has not been tested.
- `beacon serve` keeps unfinished runs and the ids of recent uploads in memory, and two copies could both
  spend the last of the day's [scoring budget](scoring.md).

What a restart costs: while `beacon serve` is away, the collector keeps up to 64 MB for it and tries
again for 5 minutes. Runs
that were unfinished in `beacon serve` at that moment are not checked as a whole, so a finding can be
missed. Their traces, metrics and messages are not affected. Restarting the collector loses the spans it
had not sent yet.

Both run as a user without root, with a read-only file system and no capabilities.
