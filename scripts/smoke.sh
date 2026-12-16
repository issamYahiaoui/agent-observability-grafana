#!/usr/bin/env bash
# Smoke-test the deployed site: the page answers, names the release, the demo media load, and the
# playground serves its first example and the Python runtime it runs in.
set -euo pipefail
url="${1:?deployment url}"
# A new workers.dev route answers 404 for a while after the first deploy, and curl's --retry
# skips 404 unless --retry-all-errors is set: retry everything for about two minutes.
retry=(--retry 12 --retry-delay 10 --retry-all-errors)
version="${2:-}"
page=$(curl -fsS "${retry[@]}" "$url/")
grep -q "Beacon" <<<"$page" || { echo "page does not mention Beacon"; exit 1; }
# The edge can serve the previous page for a short while after an upload: poll for the new release
# for about three minutes before failing, bypassing caches with a unique query string.
if [ -n "$version" ]; then
  for attempt in $(seq 1 18); do
    grep -q "$version" <<<"$page" && break
    [ "$attempt" -eq 18 ] && { echo "page does not show $version"; exit 1; }
    sleep 10
    page=$(curl -fsS -H 'Cache-Control: no-cache' "${retry[@]}" "$url/?v=$version-$attempt")
  done
fi
play=$(curl -fsS "${retry[@]}" "$url/playground/")
grep -q 'id="otlp"' <<<"$play" || { echo "playground page is missing its editor"; exit 1; }
grep -q '"passed": true' <<<"$play" || { echo "playground's first example does not conform"; exit 1; }
for asset in demo.gif walkthrough.mp4 stats.json ink.css ink.js playground/presets.json playground/beacon.zip \
  playground/worker.js playground/pyodide/pyodide.mjs playground/pyodide/pyodide.asm.wasm playground/pyodide/pyodide-lock.json; do
  curl -fsS -o /dev/null "${retry[@]}" "$url/$asset" || { echo "missing $asset"; exit 1; }
done
echo "smoke test passed: $url ($version)"
