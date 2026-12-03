# 6. Browser playground: Beacon's own Python in Pyodide

Status: accepted, 2026-12-03

## Context

Trying Beacon meant cloning it and running Docker. A visitor should be able to see what it
checks in a browser, in seconds, without a key or an account. Beacon's checks (span names,
required attributes, token placement, foreign and content attributes), its panel figures and
its trajectory builder are plain Python with pydantic at the boundary. The collector, Tempo and
Grafana cannot run in a browser.

## Decision

- The playground is a page of the existing Cloudflare site (`/playground/`), built by
  `scripts/site.py` and deployed by the same release job. No server code: nothing to rate
  limit, nothing typed leaves the page, nothing is stored.
- It runs the real package: `src/beacon/playground.py` (input limits, readable errors) on top of
  the domain code the conformance tests use, in Pyodide inside a web worker. A check that runs
  longer than 10 s is stopped and the worker restarted.
- The Pyodide runtime and the pydantic wheels are served by the site, not a CDN. The build
  downloads them once into `.cache/pyodide` and checks each wheel against the sha256 in the
  Pyodide lock file. Pyodide is pinned to 314.0.8.
- The examples are recorded fixtures with the collector's golden output (`expected.json`)
  applied to them, which is what the collector exports for those inputs; a unit test checks
  every one conforms. The page says they are recorded and that the collector and Grafana are
  not running. One example is the raw SDK output, to show what the rules fix.
- The first example's report is computed at build time by the same function and shown at once;
  the live result replaces it when Python is ready (about 4 s on a laptop).

## Consequences

The site grows by about 14 MB of runtime, cached by the browser after the first visit. A new
module imported by `beacon.playground` must be added to the bundle list in
`scripts/playground.py`; the Chromium test (`make site-test`) fails if it is missing. The
collector rules themselves are only exercised by the conformance tests, not in the browser.
