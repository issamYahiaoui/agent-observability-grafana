#!/usr/bin/env bash
# Smoke-test the deployed site: the page answers, names the release, and the demo media load.
set -euo pipefail
url="${1:?deployment url}"
# A new workers.dev route answers 404 for a while after the first deploy, and curl's --retry
# skips 404 unless --retry-all-errors is set: retry everything for about two minutes.
retry=(--retry 12 --retry-delay 10 --retry-all-errors)
version="${2:-}"
page=$(curl -fsS "${retry[@]}" "$url/")
grep -q "Beacon" <<<"$page" || { echo "page does not mention Beacon"; exit 1; }
if [ -n "$version" ]; then grep -q "$version" <<<"$page" || { echo "page does not show $version"; exit 1; }; fi
for asset in demo.gif walkthrough.mp4 stats.json; do
  curl -fsS -o /dev/null "${retry[@]}" "$url/$asset" || { echo "missing $asset"; exit 1; }
done
echo "smoke test passed: $url ($version)"
