// The playground page: presets, the editor, and rendering of the report Beacon's Python returns.
const LIMIT_MS = 10000;
const $ = (id) => document.getElementById(id);
const editor = $("otlp");
const result = $("result");
const runtime = $("runtime");
const presetBar = $("presets");

const make = (tag, className, ...children) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
};

const fmt = {
  count: (n) => n.toLocaleString("en"),
  seconds: (s) => (s === null ? "none" : s < 1 ? `${Math.round(s * 1000)} ms` : `${s.toFixed(2)} s`),
  share: (x) => (x === null ? "none" : `${(x * 100).toFixed(1)}%`),
  usd: (x) => (x === null ? "no price" : `$${x.toFixed(6)}`),
};

function block(title, ...content) {
  return make("figure", "block", make("figcaption", "", title), ...content);
}

/** A data table block; ink.js adds sorting and, with a filter label, a filter box. */
function dataTable(title, columns, rows, filter) {
  const head = make("tr", "", ...columns.map(([label, numeric]) => make("th", numeric ? "num" : "", label)));
  const body = rows.map((row) =>
    make("tr", "", ...row.map((value, i) => make("td", columns[i][1] ? "num" : "", String(value)))),
  );
  const table = make("table", "data", make("thead", "", head), make("tbody", "", ...body));
  if (filter) table.dataset.filter = filter;
  const figure = block(title, make("div", "scroll", table));
  queueMicrotask(() => window.ink.table(table));
  return figure;
}

function render(report, source) {
  if (!report.ok) {
    result.replaceChildren(
      make("p", "state fail", "Could not read this input"),
      Object.assign(make("pre", "out error", report.error), { role: "alert" }),
    );
    return;
  }
  const count = report.violations.length;
  const verdict = make(
    "div",
    "verdict",
    make("p", `state ${report.passed ? "ok" : "fail"}`, report.passed ? "Conforms" : `${count} violation${count === 1 ? "" : "s"}`),
    make("p", "meta", `${report.conventions}. ${source}`),
  );
  const problems = report.problems;
  if (problems) {
    const words = problems.length ? `${problems.length} problem${problems.length === 1 ? "" : "s"} in this run` : "No problems in this run";
    verdict.append(make("p", `state ${problems.length ? "warn" : "ok"}`, words));
  }
  const o = report.overview;
  const panels = dataTable(
    "Overview panels, computed from these spans",
    [["Panel"], ["Value", true]],
    [
      ["Agent runs", fmt.count(o.agent_runs)],
      ["Run duration", fmt.seconds(o.run_duration_s)],
      ["Tokens (in + out)", `${fmt.count(o.tokens)}`],
      ["Cost", fmt.usd(o.cost_usd)],
      ["Tool calls", fmt.count(o.tool_calls)],
      ["Tool error rate", fmt.share(o.tool_error_rate)],
      ["Cache hit share", fmt.share(o.cache_hit_share)],
      ["Time to first chunk", fmt.seconds(o.time_to_first_chunk_s)],
    ],
  );
  const parts = [verdict];
  if (problems?.length) {
    parts.push(
      dataTable(
        "Problems in this run, as beacon serve reports them",
        [["Problem"], ["Why"], ["Step"]],
        problems.map((p) => [p.title, p.detail, p.span]),
      ),
    );
  }
  if (count) {
    parts.push(
      dataTable(
        "Violations",
        [["Span"], ["Rule"], ["Detail"]],
        report.violations.map((v) => [v.span, v.rule, v.detail]),
        "Filter violations",
      ),
    );
  }
  parts.push(panels);
  parts.push(
    dataTable(
      `${report.spans.length} spans`,
      [["Name"], ["Operation"], ["Start ms", true], ["ms", true], ["Tokens in/out", true], ["Status"]],
      report.spans.map((s) => [s.name, s.operation || "none", s.start_ms, s.duration_ms, s.tokens || "", s.status]),
    ),
  );
  const tree = make("pre", "json");
  parts.push(block(report.trajectory ? "Trajectory, as an evaluator reads it" : "Trajectory: no invoke_agent span", tree));
  result.replaceChildren(...parts);
  window.ink.json(tree, report.trajectory);
}

// Presets: recorded runs, shown as such.
const presets = await fetch("presets.json").then((r) => r.json());
let current = presets[0];
const describe = (p) =>
  `${p.sdk}, ${p.made ?? `${p.method} run`}${p.normalised ? ", normalised by Beacon's collector rules" : ", as the SDK exported it"}.`;
const chips = presets.map((p) => {
  const chip = make("button", "chip", p.label);
  chip.type = "button";
  chip.addEventListener("click", () => choose(p));
  presetBar.append(chip);
  return [p, chip];
});

function choose(preset) {
  current = preset;
  editor.value = preset.text;
  for (const [p, chip] of chips) chip.setAttribute("aria-pressed", String(p === preset));
  check();
}

// The worker that runs Python. A check that runs too long restarts it.
let worker;
let live = false;
let pending = null;
let seq = 0;

function start() {
  live = false;
  worker = new Worker("worker.js", { type: "module" });
  worker.onmessage = ({ data }) => {
    if ("ready" in data) {
      live = data.ready;
      runtime.textContent = data.ready
        ? `Checked live in your browser by Beacon ${data.version} on Pyodide.`
        : `Python could not start in this browser (${data.failure}). The result shown was computed when this page was built.`;
      if (data.ready) check();
      return;
    }
    if (!pending || data.id !== pending.id) return;
    clearTimeout(pending.timer);
    const { source } = pending;
    pending = null;
    if (data.failure) render({ ok: false, error: `Python failed: ${data.failure}` });
    else render(data.report, source);
  };
}

function check() {
  if (!live) {
    runtime.textContent = "Python is still loading; the check runs as soon as it is ready.";
    return;
  }
  if (pending) clearTimeout(pending.timer);
  const id = ++seq;
  const edited = editor.value !== current.text;
  const source = edited ? "Your edited input." : describe(current);
  const timer = setTimeout(() => {
    pending = null;
    worker.terminate();
    render({ ok: false, error: `The check took longer than ${LIMIT_MS / 1000} s and was stopped. Try a smaller trace.` });
    start();
  }, LIMIT_MS);
  pending = { id, timer, source };
  worker.postMessage({ id, text: editor.value });
}

$("check").addEventListener("click", check);
$("reset").addEventListener("click", () => choose(current));
editor.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    check();
  }
});

// First paint: the first example and the result computed at build time, until Python is ready.
editor.value = current.text;
chips[0][1].setAttribute("aria-pressed", "true");
for (const [, chip] of chips.slice(1)) chip.setAttribute("aria-pressed", "false");
render(JSON.parse($("first").textContent), describe(current));
start();
