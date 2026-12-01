"""Build the static Cloudflare site (site/dist): demo, walkthrough, screenshots and the latest numbers."""

import html
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "site" / "dist"


def _version() -> str:
    match = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M)
    return f"v{match.group(1)}" if match else "unreleased"


def _rows(stats: dict[str, object]) -> str:
    readme = (ROOT / "README.md").read_text()
    block = re.search(r"<!-- STATS:START -->(.*?)<!-- STATS:END -->", readme, re.S)
    rows = [
        line
        for line in (block.group(1) if block else "").splitlines()
        if line.startswith("| ") and "---" not in line
    ]
    out: list[str] = []
    for line in rows[1:]:
        cells = [html.escape(c.strip()).replace("**", "") for c in line.strip("|").split("|")]
        out.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    return "\n".join(out) or f"<tr><td colspan=3>{html.escape(json.dumps(stats)[:200])}</td></tr>"


def build() -> Path:
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    for src, dst in [
        ("assets/demo.gif", "demo.gif"),
        ("assets/demo.png", "demo.png"),
        ("docs/walkthrough.mp4", "walkthrough.mp4"),
        ("stats/stats.json", "stats.json"),
        ("assets/logo-dark.svg", "logo.svg"),
    ]:
        if (ROOT / src).exists():
            shutil.copy(ROOT / src, DIST / dst)
    shutil.copytree(ROOT / "assets/screenshots", DIST / "screenshots")
    stats: dict[str, object] = (
        json.loads((ROOT / "stats/stats.json").read_text()) if (ROOT / "stats/stats.json").exists() else {}
    )
    shots = "".join(
        f'<figure><img src="screenshots/{p.name}" alt="{p.stem} dashboard" loading="lazy">'
        f"<figcaption>{p.stem.replace('-', ' ')}</figcaption></figure>"
        for p in sorted((ROOT / "assets/screenshots").glob("*.png"))
    )
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Beacon {_version()}</title>
<link rel="icon" href="logo.svg"><style>
:root{{--bg:#0d1117;--fg:#e6edf3;--muted:#9198a1;--accent:#f5a524;--line:#3d444d}}
body{{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 Inter,system-ui,sans-serif}}
main{{max-width:1100px;margin:0 auto;padding:32px 16px}} h1{{font-size:40px;margin:0}} a{{color:var(--accent)}}
img,video{{max-width:100%;border:1px solid var(--line);border-radius:8px}} .muted{{color:var(--muted)}}
table{{border-collapse:collapse;width:100%;font-size:14px}} td{{border-top:1px solid var(--line);padding:8px;vertical-align:top}}
.shots{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}} figcaption{{color:var(--muted)}}
code{{background:#161b22;padding:2px 6px;border-radius:4px}}</style></head><body><main>
<h1><img src="logo.svg" alt="" width="40" style="border:0;vertical-align:middle"> Beacon <span class="muted">{_version()}</span></h1>
<p>One Grafana stack for agents built on any SDK: collector rules that normalise each SDK's telemetry to the
OpenTelemetry GenAI semantic conventions v0.1.0, and dashboards built only on those names.</p>
<p><img src="demo.gif" alt="Beacon dashboards: agent overview, run drill-down, evaluation scores, voice latency"></p>
<h2>Walkthrough</h2><video src="walkthrough.mp4" poster="demo.png" controls preload="metadata"></video>
<h2>Quickstart</h2><p><code>git clone … &amp;&amp; cd agent-observability-grafana &amp;&amp; docker compose up</code>,
then open Grafana on <code>localhost:3000</code> and send OTLP to <code>localhost:4318</code>.</p>
<h2>By the numbers</h2><table>{_rows(stats)}</table>
<h2>Dashboards</h2><div class="shots">{shots}</div>
<p class="muted">MIT licensed. Part of a series of small, measured pieces of the agent stack.</p>
</main></body></html>"""
    (DIST / "index.html").write_text(page)
    (DIST / "404.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>Beacon</title><p>Not found. <a href="/">Beacon</a></p>'
    )
    return DIST


if __name__ == "__main__":
    print(f"site written to {build()}")
