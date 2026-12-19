"""Waits until Grafana at the given URL has Beacon's alert rules, and each can query its data source."""

import json
import sys
import time
import urllib.request

health: dict[str, str] = {}
for _ in range(45):
    url = f"{sys.argv[1]}/api/prometheus/grafana/api/v1/rules"
    with urllib.request.urlopen(url, timeout=10) as response:
        groups = json.load(response)["data"]["groups"]
    health = {rule["name"]: rule["health"] for group in groups for rule in group["rules"]}
    if len(health) == 3 and set(health.values()) == {"ok"}:
        print("3 alert rules installed and healthy")
        sys.exit()
    time.sleep(2)
sys.exit(f"alert rules are not healthy: {health}")
