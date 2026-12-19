# Beacon

See what your AI agents said and did, inside your own Grafana.

- **Conversations**: every conversation with its agent, runs, duration, tokens, cost and errors.
- **One conversation**: messages, tool calls with their arguments and results, model calls and sub-agents, in order.
- **Findings**: loops, repeated tool failures, missing answers and runs over budget, linked to the step.
- **Agents**: runs, error rate, cost and latency per agent and version.
- **Tools**: calls, error rate, latency and the latest failures.

## What you need

- Grafana 13.2 or later.
- Tempo, Loki and Prometheus data sources that receive telemetry from the
  [Beacon collector](https://github.com/issamYahiaoui/agent-observability-grafana). The plugin reads the
  OpenTelemetry GenAI names that the collector writes, whatever SDK your agents use.

## Set up

1. Install it as described in the
   [install guide](https://github.com/issamYahiaoui/agent-observability-grafana/blob/main/docs/install.md). It is not
   signed yet, so Grafana has to allow its id: `GF_PLUGINS_ALLOW_LOADING_UNSIGNED_PLUGINS=issamyahiaoui-beacon-app`.
2. Enable Beacon under **Administration > Plugins and data > Plugins**.
3. On its **Settings** tab, choose your data sources. They default to the uids `tempo`, `loki` and `prometheus`.

Messages are only recorded when the collector runs with `BEACON_CAPTURE_CONTENT=true`. Everyone who can query the
Loki data source can then read them.
