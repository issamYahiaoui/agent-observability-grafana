## [0.11.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.10.0...v0.11.0) (2026-12-17)

### Features

* **replay:** score runs with agent-trajectory-evals when it is installed ([116a440](https://github.com/issamYahiaoui/agent-observability-grafana/commit/116a440c23a8f68ea12bf858ce962cf10218834e))

### Bug Fixes

* **replay:** give replayed trajectories a task id and their cost ([60a90e3](https://github.com/issamYahiaoui/agent-observability-grafana/commit/60a90e30a5bb0525bb17177da9c0cc94d9f05013))

## [0.10.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.9.0...v0.10.0) (2026-12-16)

### Features

* **examples:** tail sampling after Beacon with exact derived metrics ([4eaa615](https://github.com/issamYahiaoui/agent-observability-grafana/commit/4eaa615c4c5bb33d5658d0a2b67998230ef1b22c))

### Bug Fixes

* **deploy:** wait for the new release page before failing the smoke test ([08065fa](https://github.com/issamYahiaoui/agent-observability-grafana/commit/08065fac47115f6b9093f4f30ac2148c5dd67623))

## [0.9.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.8.0...v0.9.0) (2026-12-15)

### Features

* **drift:** list used conventions names that upstream renamed or removed ([cdbed53](https://github.com/issamYahiaoui/agent-observability-grafana/commit/cdbed53ffbde3187740271ad46bc27249e3eb121))

## [0.8.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.7.0...v0.8.0) (2026-12-14)

### Features

* **demo:** capture each dashboard in Grafana's light theme as well ([160a82a](https://github.com/issamYahiaoui/agent-observability-grafana/commit/160a82a229114bbb3adcb18ca9538cfc8e957d0c))
* **site:** show the dashboard screenshot that matches the page theme ([f70c28d](https://github.com/issamYahiaoui/agent-observability-grafana/commit/f70c28d1af33e2506e10fc0e3114fbb5881cc65b))

## [0.7.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.6.0...v0.7.0) (2026-12-11)

### Features

* **grafana:** open a span's run logs in Loki from the trace view ([d42c65f](https://github.com/issamYahiaoui/agent-observability-grafana/commit/d42c65f4d909e4fb1c7891048b70d2d49684bd25))

## [0.6.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.5.0...v0.6.0) (2026-12-10)

### Features

* **collector:** label native GenAI spans with their tracer name ([a991125](https://github.com/issamYahiaoui/agent-observability-grafana/commit/a991125a00eed261a3f9ea711a91e1c525c96071))

### Bug Fixes

* **collector:** count generate_content and text_completion spans as inference ([074822a](https://github.com/issamYahiaoui/agent-observability-grafana/commit/074822ad6e4dfb1d3e6158f25c31a58ac4cba5a1))

## [0.5.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.4.0...v0.5.0) (2026-12-09)

### Features

* **collector:** derive GenAI metrics from Claude Code api_request and tool_result events ([f2e745d](https://github.com/issamYahiaoui/agent-observability-grafana/commit/f2e745dd0dc90057e27a1e48280e89fef650745a))
* **recorders:** record Claude Code metrics and events without beta tracing ([c4616bb](https://github.com/issamYahiaoui/agent-observability-grafana/commit/c4616bb2059a1e63e23aabe14555245ab1701c95))

### Bug Fixes

* **collector:** load the Claude Code events rule in the collector image ([699d892](https://github.com/issamYahiaoui/agent-observability-grafana/commit/699d892258ffb0ccdada148ce633a6a93cb69bd9))

## [0.4.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.3.1...v0.4.0) (2026-12-08)

### Features

* **collector:** keep model prices as data and generate the cost rule ([55e2cf7](https://github.com/issamYahiaoui/agent-observability-grafana/commit/55e2cf7fe983befcf493d0322f1cb948f6fb35db))
* **recorders:** record LiveKit Agents and Pipecat voice turns with fake plugins ([6d5412d](https://github.com/issamYahiaoui/agent-observability-grafana/commit/6d5412de0012d4cfb09ea8866080b60582cced24))

### Bug Fixes

* **collector:** normalise voice spans as LiveKit Agents 1.9 and Pipecat 1.18 export them ([e77a113](https://github.com/issamYahiaoui/agent-observability-grafana/commit/e77a113232ffba0f48b8cd6002555ac4f63b4cd9))

## [0.3.1](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.3.0...v0.3.1) (2026-12-06)

### Bug Fixes

* take the shared stylesheet with the violet accent ([ec27861](https://github.com/issamYahiaoui/agent-observability-grafana/commit/ec278615a67a4b9bac4dd5c3a3e92a6495e8795e))

## [0.3.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.2.0...v0.3.0) (2026-12-04)

### Features

* **collector:** lift Claude tool failures onto the execute_tool span ([7aa0154](https://github.com/issamYahiaoui/agent-observability-grafana/commit/7aa0154cb56281f2687bed4330e71d613ca2b386))

### Bug Fixes

* **site:** update the shared stylesheet (chip borders, select arrow) ([acb065d](https://github.com/issamYahiaoui/agent-observability-grafana/commit/acb065d3676f2b50e788dde18a484b7665ce830e))
* **test:** let several local collectors run at once ([1fae77c](https://github.com/issamYahiaoui/agent-observability-grafana/commit/1fae77c0a695fa1197ee6b039a0472f4236bc646))

## [0.2.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.1.2...v0.2.0) (2026-12-03)

### Features

* overview figures from spans and a playground entry point ([a71a012](https://github.com/issamYahiaoui/agent-observability-grafana/commit/a71a012285df59ebc04ba97cd2a2a1f5029abb4e))
* **site:** browser playground running Beacon's Python in Pyodide ([9e7cdbb](https://github.com/issamYahiaoui/agent-observability-grafana/commit/9e7cdbb308851d3e8d32dcf737bbe0b9375e5866))

## [0.1.2](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.1.1...v0.1.2) (2026-12-02)

### Bug Fixes

* **deploy:** retry the smoke test on 404 while a new workers.dev route propagates ([964a577](https://github.com/issamYahiaoui/agent-observability-grafana/commit/964a5775398b163a2a8785947ccd30d82eddecde))

## [0.1.1](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.1.0...v0.1.1) (2026-12-02)

### Bug Fixes

* **demo:** step the GIF width down until the short demo fits the 5 MB budget ([f4902a6](https://github.com/issamYahiaoui/agent-observability-grafana/commit/f4902a6d890a5716387deaa0475acec1061eba0d))

## [0.1.0](https://github.com/issamYahiaoui/agent-observability-grafana/compare/v0.0.0...v0.1.0) (2026-12-02)

### Features

* **collector:** normalisation rules for each SDK onto GenAI conventions v0.1.0 ([762496f](https://github.com/issamYahiaoui/agent-observability-grafana/commit/762496f4738cce7e46c4ab110e3a7b7f0c63ed06))
* conformance runner, sample data, replay and bench in the beacon package ([cd65c74](https://github.com/issamYahiaoui/agent-observability-grafana/commit/cd65c74d7e44db8f0124766103a89e54f5864e24))
* **dashboards:** agent overview, run drill-down, eval scores and voice latency ([bca5134](https://github.com/issamYahiaoui/agent-observability-grafana/commit/bca51341b9ae95d5e1f1eec35a1b92f3e0f70520))
* **fixtures:** record telemetry from eight agent SDKs with fake models ([a421140](https://github.com/issamYahiaoui/agent-observability-grafana/commit/a421140b8c0502c2834524801f80936fbfc5ef46))
* **helpers:** FastAPI setup_telemetry with OTLP export and trace ids in JSON logs ([457992e](https://github.com/issamYahiaoui/agent-observability-grafana/commit/457992e070adc8b0e956cd4e2dedb40421a618a4))
* **helpers:** NestJS createTracedApp with Zod config and trace-aware JSON logger ([2c8a288](https://github.com/issamYahiaoui/agent-observability-grafana/commit/2c8a28861e8587b0f94aa25b0adbb8d6ecf606cf))
* **stack:** compose stack on grafana/otel-lgtm with collector and sample data ([c5d8fc3](https://github.com/issamYahiaoui/agent-observability-grafana/commit/c5d8fc31dd08cca1e6c99f42e02d7a5a826f45fa))

# Changelog

Entries are written by semantic-release from conventional commits when a release is cut on `main`.
