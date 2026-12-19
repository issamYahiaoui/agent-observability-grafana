#!/usr/bin/env bash
# The install test: see the install-test target in the Makefile. Leaves nothing running.
set -euo pipefail
cd "$(dirname "$0")/.."

export GRAFANA_PORT="${GRAFANA_PORT:-3600}" TEMPO_OTLP_PORT="${TEMPO_OTLP_PORT:-4518}"
export LOKI_PORT="${LOKI_PORT:-3610}" PROMETHEUS_PORT="${PROMETHEUS_PORT:-9190}"
export OTLP_GRPC_PORT="${OTLP_GRPC_PORT:-4617}" OTLP_HTTP_PORT="${OTLP_HTTP_PORT:-4618}"
export BEACON_TEMPO_OTLP_ENDPOINT="http://host.docker.internal:$TEMPO_OTLP_PORT"
export BEACON_LOKI_URL="http://host.docker.internal:$LOKI_PORT"
export BEACON_PROMETHEUS_OTLP_ENDPOINT="http://host.docker.internal:$PROMETHEUS_PORT/api/v1/otlp"
export BEACON_CAPTURE_CONTENT=true

theirs=(docker compose -f tests/install/compose.yaml)
ours=(docker compose -f examples/existing-grafana/compose.yaml)

finish() {
  status=$?
  if [ "$status" -ne 0 ]; then
    "${theirs[@]}" logs --tail 60
    "${ours[@]}" logs --tail 60
  fi
  "${ours[@]}" down -v --remove-orphans
  "${theirs[@]}" down -v
  exit "$status"
}
trap finish EXIT

# the rules with that Grafana's data source uids, as docs/install.md says
sed -E 's/datasourceUid: (prometheus|loki)/datasourceUid: own-\1/' ops/grafana/alerts.yaml > tests/install/.alerts.yaml
"${theirs[@]}" up -d --wait
"${ours[@]}" up -d --build --wait
# recorded runs of real SDKs, which one of the tests opens
"${ours[@]}" run -d --no-deps -e BEACON_OTLP_ENDPOINT=http://collector:4318 serve sample-data

GRAFANA_URL="http://localhost:$GRAFANA_PORT" BEACON_OTLP_URL="http://localhost:$OTLP_HTTP_PORT" \
  pnpm -C plugin exec playwright test "$@"

# every alert rule is installed and can query its data source; each is evaluated once a minute
python3 - "http://localhost:$GRAFANA_PORT/api/prometheus/grafana/api/v1/rules" <<'PY'
import json, sys, time, urllib.request

for _ in range(45):
    groups = json.load(urllib.request.urlopen(sys.argv[1], timeout=10))["data"]["groups"]
    health = {r["name"]: r["health"] for g in groups for r in g["rules"]}
    if len(health) == 3 and set(health.values()) == {"ok"}:
        sys.exit(print("3 alert rules installed and healthy"))
    time.sleep(2)
sys.exit(f"alert rules are not healthy: {health}")
PY
