"""The README and the site show each dashboard in the reader's theme, so every screenshot must
exist in both Grafana themes and the README must switch between them."""

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "assets" / "screenshots"
DASHBOARDS = ["agent-overview", "run-drilldown", "eval-scores", "voice-latency"]


def _site(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    # site.py imports its sibling modules from scripts/
    monkeypatch.setattr(sys, "path", [str(ROOT / "scripts"), *sys.path])
    spec = importlib.util.spec_from_file_location("beacon_site", ROOT / "scripts" / "site.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_dashboard_has_a_dark_and_a_light_screenshot() -> None:
    names = sorted(p.name for p in SHOTS.glob("*.png"))
    assert names == sorted(f"{d}-{t}.png" for d in DASHBOARDS for t in ("dark", "light"))


def test_readme_switches_each_screenshot_with_the_github_theme() -> None:
    readme = (ROOT / "README.md").read_text()
    refs = re.findall(r"assets/screenshots/([\w-]+\.png)(#gh-(?:light|dark)-mode-only)?", readme)
    assert refs, "README shows no screenshots"
    assert all(fragment for _, fragment in refs), "a screenshot is shown in both themes"
    for dashboard in DASHBOARDS:
        assert f"assets/screenshots/{dashboard}-light.png#gh-light-mode-only" in readme
        assert f"assets/screenshots/{dashboard}-dark.png#gh-dark-mode-only" in readme


def test_capture_script_writes_both_themes() -> None:
    script = (ROOT / "demo" / "capture.mjs").read_text()
    assert "const THEMES = ['dark', 'light'];" in script
    assert "&theme=${theme}" in script


def test_site_pairs_the_screenshots_by_theme(monkeypatch: pytest.MonkeyPatch) -> None:
    html = _site(monkeypatch)._shots()
    assert html.count("<figure>") == len(DASHBOARDS)
    for dashboard in DASHBOARDS:
        for theme in ("dark", "light"):
            assert f'class="media shot-{theme}" src="screenshots/{dashboard}-{theme}.png"' in html
