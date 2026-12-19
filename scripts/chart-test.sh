#!/usr/bin/env bash
# Installs the Helm chart next to somebody else's Grafana, Tempo, Loki and Prometheus, and opens a
# conversation in that Grafana. Needs a throwaway cluster that already has the image beacon:local, and
# plugin/release/issamyahiaoui-beacon-app.zip (`make plugin-zip`).
# Usage: KUBECONFIG=<file of that cluster only> scripts/chart-test.sh
set -euo pipefail
cd "$(dirname "$0")/.."
# Never the default file: its current context can be somebody's real cluster.
export KUBECONFIG="${KUBECONFIG:?point it at a file that holds only the throwaway cluster}"
[ "$(kubectl config get-contexts -o name | wc -l)" -eq 1 ] || { echo "KUBECONFIG has more than one context"; exit 1; }

token=chart-test
finish() {
  status=$?
  if [ "$status" -ne 0 ]; then
    kubectl get pods -A -o wide
    kubectl describe pods -n agents | tail -40
    for app in beacon-collector beacon-serve; do kubectl logs -n agents "deploy/$app" --tail 60 || true; done
    kubectl logs -n monitoring deploy/grafana -c grafana --tail 60 || true
  fi
  kill $(jobs -p) 2>/dev/null || true
  exit "$status"
}
trap finish EXIT

kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -
kubectl create configmap plugin-zip -n monitoring --from-file plugin/release/issamyahiaoui-beacon-app.zip \
  --dry-run=client -o yaml | kubectl apply --server-side -f -
kubectl apply -f tests/chart/stack.yaml
kubectl create namespace agents --dry-run=client -o yaml | kubectl apply -f -
kubectl create secret generic beacon -n agents --from-literal=BEACON_AGENTO11Y_TOKEN="$token" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl rollout status -n monitoring deploy/stores deploy/zip --timeout 300s

helm upgrade --install beacon charts/beacon -n agents --wait --timeout 180s \
  --set tempo.otlpEndpoint=http://stores.monitoring:4318 \
  --set loki.url=http://stores.monitoring:3100 \
  --set prometheus.otlpEndpoint=http://stores.monitoring:9090/api/v1/otlp \
  --set serve.image=beacon:local --set existingSecret=beacon --set captureContent=true \
  --set grafana.namespace=monitoring --set grafana.dataSources.tempo=own-tempo \
  --set grafana.dataSources.loki=own-loki --set grafana.dataSources.prometheus=own-prometheus
helm upgrade --install grafana -n monitoring \
  https://github.com/grafana-community/helm-charts/releases/download/grafana-15.5.0/grafana-15.5.0.tgz \
  -f examples/kubernetes/grafana.yaml -f tests/chart/grafana.yaml --wait --timeout 300s

# what the pods really run as, not what the chart asks for
for app in collector serve; do
  pod=$(kubectl get pod -n agents -l "app.kubernetes.io/component=$app" -o name)
  kubectl get -n agents "$pod" -o json | python3 -c '
import json, sys
pod = json.load(sys.stdin)
(status,), (spec,) = pod["status"]["containerStatuses"], pod["spec"]["containers"]
uid = status["user"]["linux"]["uid"]
assert uid != 0, "runs as root"
assert spec["resources"]["limits"]["memory"], "no memory limit"
assert status["restartCount"] == 0, "restarted"
print(pod["metadata"]["name"], "runs as uid", uid, "within", spec["resources"]["limits"])'
done

kubectl port-forward -n monitoring svc/grafana 3700:80 >/dev/null &
kubectl port-forward -n agents svc/beacon-collector 4718:4318 >/dev/null &
kubectl port-forward -n agents svc/beacon-serve 4720:4320 >/dev/null &
curl -sf --retry 20 --retry-connrefused --retry-delay 1 http://localhost:3700/api/health
for uid in beacon-overview beacon-evals beacon-run beacon-voice; do
  curl -sf --retry 10 --retry-all-errors --retry-delay 2 -o /dev/null "http://localhost:3700/api/dashboards/uid/$uid"
done

GRAFANA_URL=http://localhost:3700 BEACON_OTLP_URL=http://localhost:4718 BEACON_SERVE_URL=http://localhost:4720 \
  BEACON_AGENTO11Y_TOKEN="$token" pnpm -C plugin exec playwright test -g 'reads a conversation in order|agento11y SDK uploaded'
python3 scripts/check-alerts.py http://localhost:3700
