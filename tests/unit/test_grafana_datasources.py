"""Beacon's Grafana datasources: the uids the dashboards use, and a span-to-logs link that finds logs."""

import json
import re
from typing import Any, cast

import yaml

from tests.conftest import ROOT

GRAFANA = ROOT / "ops" / "grafana"
IMAGE_FILE = "/otel-lgtm/grafana/conf/provisioning/datasources/grafana-datasources.yaml"


def _datasources() -> dict[str, dict[str, Any]]:
    doc = cast(dict[str, Any], yaml.safe_load((GRAFANA / "datasources.yaml").read_text()))
    return {d["uid"]: d for d in cast(list[dict[str, Any]], doc["datasources"])}


def _traces_to_logs() -> dict[str, Any]:
    return cast(dict[str, Any], _datasources()["tempo"]["jsonData"]["tracesToLogsV2"])


def test_compose_mounts_the_file_over_the_image_datasources() -> None:
    compose = (ROOT / "docker-compose.yml").read_text()
    assert f"./ops/grafana/datasources.yaml:{IMAGE_FILE}:ro" in compose


def test_every_dashboard_datasource_is_provisioned_with_its_type() -> None:
    provisioned = {uid: d["type"] for uid, d in _datasources().items()}
    for path in (GRAFANA / "dashboards").glob("*.json"):
        used = re.findall(r'"type": "(\w+)", "uid": "(\w+)"', json.dumps(json.loads(path.read_text())))
        assert used, f"{path.name} names no datasource"
        for kind, uid in used:
            assert provisioned.get(uid) == kind, f"{path.name} uses {kind}/{uid}"


def test_tempo_links_spans_to_loki() -> None:
    link = _traces_to_logs()
    assert link["datasourceUid"] == "loki"
    assert _datasources()["loki"]["type"] == "loki"


def test_span_logs_query_matches_the_trace_on_every_service() -> None:
    """Scores are logged by the evaluator's service, not the agent's, so the query cannot pin one."""
    link = _traces_to_logs()
    assert link["customQuery"] is True
    assert link["query"] == '{service_name=~".+"} | trace_id = "$${__trace.traceId}"'


def test_span_logs_window_reaches_before_and_after_the_span() -> None:
    link = _traces_to_logs()
    assert link["spanStartTimeShift"].startswith("-")
    assert not link["spanEndTimeShift"].startswith("-")
    assert link["spanEndTimeShift"] not in {"0", "0s"}


def test_loki_lines_link_back_to_tempo_by_trace_id() -> None:
    fields = _datasources()["loki"]["jsonData"]["derivedFields"]
    assert any(f["matcherRegex"] == "trace_id" and f["datasourceUid"] == "tempo" for f in fields)
