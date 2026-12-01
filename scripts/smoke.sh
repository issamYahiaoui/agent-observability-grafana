#!/usr/bin/env bash
# Smoke-test the deployed site: the page answers, names the release, and the demo media load.
set -euo pipefail
url="${1:?deployment url}"
version="${2:-}"
page=$(curl -fsS --retry 5 --retry-delay 5 "$url/")
grep -q "Beacon" <<<"$page" || { echo "page does not mention Beacon"; exit 1; }
if [ -n "$version" ]; then grep -q "$version" <<<"$page" || { echo "page does not show $version"; exit 1; }; fi
for asset in demo.gif walkthrough.mp4 stats.json; do
  curl -fsS -o /dev/null --retry 3 "$url/$asset" || { echo "missing $asset"; exit 1; }
done
echo "smoke test passed: $url ($version)"
