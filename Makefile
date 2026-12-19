# Beacon developer commands. Python via uv, the NestJS helper via pnpm, the stack via docker compose.
.PHONY: dev down test test-python test-node lint typecheck conformance conformance-update drift dashboards \
        dashboards-check prices prices-check bench stats stats-check e2e demo site site-test ink install \
        plugin plugin-check plugin-e2e plugin-zip install-test chart

UV ?= uv
NEST = packages/nestjs
PLUGIN = plugin

install:
	$(UV) sync
	pnpm -C $(NEST) install --frozen-lockfile

dev:
	docker compose up --build

down:
	docker compose down

test: test-python test-node

test-python:
	$(UV) run pytest

test-node:
	pnpm -C $(NEST) test

lint: dashboards-check prices-check
	$(UV) run ruff check src tests ops scripts examples
	$(UV) run ruff format --check src tests ops scripts examples
	pnpm -C $(NEST) lint

typecheck:
	$(UV) run pyright
	pnpm -C $(NEST) typecheck

conformance:
	$(UV) run beacon conformance

conformance-update:
	$(UV) run beacon conformance --update
	BEACON_UPDATE_GOLDENS=1 $(UV) run pytest -q tests/integration/test_content_capture.py

# Names Beacon uses that the GenAI conventions renamed, deprecated or removed since the pin
REF ?= main
drift:
	$(UV) run beacon drift --ref $(REF)

dashboards:
	$(UV) run python ops/grafana/generate.py

dashboards-check:
	$(UV) run python ops/grafana/generate.py --check

prices:
	$(UV) run beacon prices

prices-check:
	$(UV) run beacon prices --check

bench:
	$(UV) run beacon bench --runs 30 --warmup 5 --out bench/results.json

stats:
	$(UV) run python scripts/stats.py

stats-check:
	$(UV) run python scripts/stats.py --check

e2e:
	BEACON_STACK=1 $(UV) run pytest tests/e2e

demo:
	node demo/capture.mjs

site:
	$(UV) run python scripts/site.py

# Drive the built playground in Chromium (needs playwright: npm install --no-save playwright@1)
site-test: site
	node tests/site/playground.mjs site/dist

# Refresh the shared stylesheet, behaviour script and fonts; never edit the downloaded copies
ink:
	scripts/fetch-ink.sh

# The Grafana app. `make dev` builds it inside Docker, so these are only needed to work on it.
plugin:
	pnpm -C $(PLUGIN) install --frozen-lockfile
	pnpm -C $(PLUGIN) build

# The Helm chart as it is released: charts/release/beacon-chart.tgz
chart: VERSION ?= 0.0.0
chart:
	rm -rf charts/release && mkdir -p charts/release
	helm package charts/beacon --version $(VERSION) --app-version $(VERSION) -d charts/release
	mv charts/release/beacon-$(VERSION).tgz charts/release/beacon-chart.tgz

# The file people install: plugin/release/issamyahiaoui-beacon-app.zip
plugin-zip: plugin
	rm -rf $(PLUGIN)/release && mkdir -p $(PLUGIN)/release/issamyahiaoui-beacon-app
	cp -R $(PLUGIN)/dist/ $(PLUGIN)/release/issamyahiaoui-beacon-app/
	cd $(PLUGIN)/release && zip -qr issamyahiaoui-beacon-app.zip issamyahiaoui-beacon-app && rm -r issamyahiaoui-beacon-app

# Install that zip into a plain Grafana (GRAFANA_VERSION) next to plain Tempo, Loki and Prometheus,
# as docs/install.md says, and open a conversation. Needs Chromium, like plugin-e2e.
install-test: plugin-zip
	scripts/install-test.sh

plugin-check: plugin
	pnpm -C $(PLUGIN) lint
	pnpm -C $(PLUGIN) typecheck
	pnpm -C $(PLUGIN) test

# Needs a running stack and Chromium: pnpm -C plugin exec playwright install chromium
plugin-e2e:
	pnpm -C $(PLUGIN) e2e
