# Install Beacon into the Grafana you already run

You need Grafana 13.2 or later, and Tempo, Loki and Prometheus that the collector can reach. CI
installs the released plugin this way into Grafana 13.2.0 and 13.4.0 and opens a conversation.

## 1. Send telemetry through the collector

The collector turns what each SDK sends into one set of names. `beacon serve` checks finished runs
and, if you ask for it, keeps the messages. On Kubernetes, install both with
[the Helm chart](kubernetes.md). Otherwise they run from this repository:

```sh
git clone https://github.com/issamYahiaoui/agent-observability-grafana && cd agent-observability-grafana

export BEACON_TEMPO_OTLP_ENDPOINT=http://host.docker.internal:4318
export BEACON_LOKI_URL=http://host.docker.internal:3100
export BEACON_PROMETHEUS_OTLP_ENDPOINT=http://host.docker.internal:9090/api/v1/otlp
docker compose -f examples/existing-grafana/compose.yaml up -d --build
```

`host.docker.internal` is your own machine, seen from inside a container. If Tempo already uses port
4318 there, give the collector another one: `OTLP_HTTP_PORT=4618 OTLP_GRPC_PORT=4617`. Then point your
agents at the collector instead of at Tempo.

What the three need:

| | Needs | Why |
|---|---|---|
| Tempo | an OTLP/HTTP receiver | the collector sends traces with OTLP |
| Loki 3 or later | nothing for findings and messages; `compactor` and `limits_config` from [`ops/loki/loki.yaml`](../ops/loki/loki.yaml) to delete messages after 7 days | without retention, messages stay for ever |
| Prometheus 3 or later | `--web.enable-otlp-receiver`, and `otlp.promote_resource_attributes: [service.name]` in its configuration | metrics arrive over OTLP, and the dashboards filter by service |

For Mimir, use its OTLP address (`…/otlp`) as `BEACON_PROMETHEUS_OTLP_ENDPOINT`. If your stores need a
tenant or a login, add a collector configuration of your own after
[`backends.yaml`](../collector/backends.yaml), with `headers` on its three exporters; for
`beacon serve`, see [the Loki settings](messages.md#use-your-own-loki).

## 2. Install the plugin

The plugin is not signed yet, so Grafana must be told to accept it. In the environment of your Grafana:

```sh
GF_PLUGINS_ALLOW_LOADING_UNSIGNED_PLUGINS=issamyahiaoui-beacon-app
GF_PLUGINS_PREINSTALL_SYNC=issamyahiaoui-beacon-app@@https://github.com/issamYahiaoui/agent-observability-grafana/releases/latest/download/issamyahiaoui-beacon-app.zip
```

Grafana downloads it when it starts. Without access to GitHub, unpack the zip into Grafana's plugin
folder instead (`/var/lib/grafana/plugins` in the official image).

This needs a Grafana whose configuration you control.

## 3. Choose the data sources

Open **Administration > Plugins and data > Plugins > Beacon**, enable it, and choose your Tempo, Loki
and Prometheus under **Settings**. Or provision it:

```yaml
# /etc/grafana/provisioning/plugins/beacon.yaml
apiVersion: 1
apps:
  - type: issamyahiaoui-beacon-app
    jsonData: { tempo: <uid>, loki: <uid>, prometheus: <uid> }
```

**More apps > Beacon** now lists conversations. To see their text, set `BEACON_CAPTURE_CONTENT=true`
in step 1, and first read [who can see it](messages.md#where-it-is-and-who-can-read-it).

## 4. Add the dashboards

Import the files in [`ops/grafana/dashboards`](../ops/grafana/dashboards), or provision the folder. They
expect data sources with the uids `tempo`, `loki` and `prometheus`; if yours differ, replace those
first. The conversation page links to the run dashboard.

## 5. Add the alert rules

Copy [`ops/grafana/alerts.yaml`](../ops/grafana/alerts.yaml) to `/etc/grafana/provisioning/alerting/` and restart
Grafana. If your data sources have other uids, write them in first:

```sh
sed -E 's/datasourceUid: prometheus/datasourceUid: <uid>/; s/datasourceUid: loki/datasourceUid: <uid>/' \
  ops/grafana/alerts.yaml > beacon-alerts.yaml
```

[What each rule watches](findings.md#alerts), and where to change its threshold.
