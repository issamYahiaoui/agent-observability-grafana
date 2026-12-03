#!/usr/bin/env bash
# Download the shared black and white stylesheet, its behaviour script and fonts into site/static.
# The copies are kept as downloaded; Beacon's own rules live in site/static/site.css.
set -euo pipefail
base="https://raw.githubusercontent.com/issamYahiaoui/agent-stack/main/site"
dest="$(dirname "$0")/../site/static"
mkdir -p "$dest/fonts"
for file in ink.css ink.js; do curl -fsSL "$base/$file" -o "$dest/$file"; done
for font in outfit-500 outfit-600 dm-sans-400 dm-sans-500 jetbrains-mono-400; do
  curl -fsSL "$base/fonts/$font.woff2" -o "$dest/fonts/$font.woff2"
done
curl -fsSL "$base/fonts/OFL.txt" -o "$dest/fonts/OFL.txt"
echo "ink files refreshed in site/static"
