// Generates every demo asset from a running stack (`docker compose up`, a few minutes of sample data):
//   assets/screenshots/<dashboard>-{dark,light}.png  dashboard screenshots in both Grafana themes
//   assets/demo.gif, assets/demo.png  short demo (under 30 s, under 5 MB) and its still fallback
//   docs/walkthrough.mp4      1 to 3 minute captioned walkthrough
// Usage: node demo/capture.mjs   (needs playwright and ffmpeg; GRAFANA_URL defaults to localhost:3000)
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readdirSync, renameSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const GRAFANA = process.env.GRAFANA_URL ?? 'http://localhost:3000';
const ROOT = new URL('..', import.meta.url).pathname;
const VIEW = { width: 1440, height: 900 };
// The README picks one per GitHub theme; Grafana takes the theme as a URL parameter.
const THEMES = ['dark', 'light'];

async function scoredTraceId() {
  const now = BigInt(Date.now()) * 1_000_000n;
  const params = new URLSearchParams({
    query: '{service_name=~".+"} | gen_ai_evaluation_name != ""',
    limit: '1',
    direction: 'backward',
    start: String(now - 900n * 1_000_000_000n),
    end: String(now - 90n * 1_000_000_000n),
  });
  const res = await fetch(`${GRAFANA}/api/datasources/proxy/uid/loki/loki/api/v1/query_range?${params}`);
  const body = await res.json();
  return body.data.result[0].stream.trace_id;
}

const caption = (page, text) =>
  page.evaluate((t) => {
    let el = document.getElementById('beacon-caption');
    if (!el) {
      el = document.createElement('div');
      el.id = 'beacon-caption';
      Object.assign(el.style, {
        position: 'fixed', left: '50%', bottom: '28px', transform: 'translateX(-50%)', zIndex: 99999,
        background: 'rgba(17,18,23,0.92)', color: '#fff', font: '600 22px/1.35 Inter, system-ui, sans-serif',
        padding: '12px 22px', borderRadius: '10px', border: '1px solid #f5a524', maxWidth: '80%',
        textAlign: 'center', boxShadow: '0 6px 24px rgba(0,0,0,.4)',
      });
      document.body.appendChild(el);
    }
    el.textContent = t;
  }, text);

async function open(page, path) {
  await page.goto(`${GRAFANA}${path}`, { waitUntil: 'networkidle' });
  await page.waitForTimeout(2500);
}

async function screenshots(browser, traceId) {
  const page = await browser.newPage({ viewport: VIEW, deviceScaleFactor: 2 });
  const shots = {
    'agent-overview': '/d/beacon-overview?kiosk&from=now-30m&to=now',
    'run-drilldown': `/d/beacon-run?kiosk&var-trace_id=${traceId}&from=now-1h&to=now`,
    'eval-scores': '/d/beacon-evals?kiosk&from=now-1h&to=now',
    'voice-latency': '/d/beacon-voice?kiosk&from=now-30m&to=now',
  };
  for (const [name, path] of Object.entries(shots)) {
    for (const theme of THEMES) {
      await open(page, `${path}&theme=${theme}`);
      await page.screenshot({ path: join(ROOT, 'assets/screenshots', `${name}-${theme}.png`) });
    }
  }
  await page.close();
}

async function record(browser, size, script) {
  const dir = mkdtempSync(join(tmpdir(), 'beacon-video-'));
  const context = await browser.newContext({ viewport: size, recordVideo: { dir, size } });
  const page = await context.newPage();
  await script(page);
  await context.close();
  const file = readdirSync(dir).find((f) => f.endsWith('.webm'));
  return { dir, file: join(dir, file) };
}

const GIF_BUDGET_MB = 5;
// Widths from sharpest to smallest; the first that fits the budget is kept. How well frames
// compress depends on how busy the dashboards are, so one fixed width can overshoot in CI.
// Width is the lever: GIF frames store only changed pixels, so fewer fps or colours barely help.
const GIF_WIDTHS = [960, 864, 768, 640];

function encodeGif(video, gif) {
  let mb = Infinity;
  for (const width of GIF_WIDTHS) {
    execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', video, '-vf',
      `fps=8,scale=${width}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer:bayer_scale=4`,
      gif]);
    mb = statSync(gif).size / 1e6;
    console.log(`demo.gif at ${width} px: ${mb.toFixed(1)} MB`);
    if (mb <= GIF_BUDGET_MB) break;
  }
  return mb;
}

async function shortDemo(browser, traceId) {
  const { dir, file } = await record(browser, { width: 1280, height: 720 }, async (page) => {
    await open(page, '/d/beacon-overview?kiosk&from=now-30m&to=now');
    await caption(page, 'Eight agent SDKs, one set of GenAI names: runs, tokens, cost, tool errors');
    await page.waitForTimeout(4500);
    await page.mouse.wheel(0, 700);
    await caption(page, 'Inference latency and time to first chunk, per model');
    await page.waitForTimeout(3500);
    await open(page, `/d/beacon-run?kiosk&var-trace_id=${traceId}&from=now-1h&to=now`);
    await caption(page, 'Drill into one run: invoke_agent > chat / execute_tool, with its logs');
    await page.waitForTimeout(5000);
    await open(page, '/d/beacon-evals?kiosk&from=now-1h&to=now');
    await caption(page, 'Evaluation scores over time, split by git commit');
    await page.waitForTimeout(4000);
    await open(page, '/d/beacon-voice?kiosk&from=now-30m&to=now');
    await caption(page, 'Voice turns: STT, end of turn, LLM, TTS, for LiveKit Agents and Pipecat');
    await page.waitForTimeout(4000);
  });
  const gif = join(ROOT, 'assets/demo.gif');
  const mb = encodeGif(file, gif);
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-ss', '3', '-i', file, '-frames:v', '1',
    join(ROOT, 'assets/demo.png')]);
  rmSync(dir, { recursive: true, force: true });
  if (mb > GIF_BUDGET_MB) throw new Error(`demo.gif is ${mb.toFixed(1)} MB, over the ${GIF_BUDGET_MB} MB budget`);
}

const STEPS = [
  ['/d/beacon-overview?kiosk&from=now-30m&to=now', 0, [
    'Beacon: one Grafana stack for agents built on any SDK',
    'The collector rewrites each SDK\'s telemetry onto the OpenTelemetry GenAI conventions v0.1.0',
    'So this dashboard uses only gen_ai.* names: agent runs, duration, tokens, cost, tool error rate',
  ]],
  ['/d/beacon-overview?kiosk&from=now-30m&to=now', 800, [
    'Tokens per minute by model, including prompt-cache reads',
    'Cost comes from a price table in the collector rules, per inference span',
  ]],
  ['/d/beacon-overview?kiosk&from=now-30m&to=now', 1600, [
    'Inference latency and time to first chunk, whichever SDK produced the call',
    'Tool error rate per SDK, and the most recent agent runs from Tempo',
  ]],
  ['/d/beacon-run?kiosk&var-trace_id=TRACE&from=now-1h&to=now', 0, [
    'Drill-down: one run, end to end',
    'invoke_agent at the top, then chat {model} and execute_tool {tool} spans',
    'Below: the inference calls with tokens and cost, and the logs and evaluation events of this trace',
  ]],
  ['/d/beacon-evals?kiosk&from=now-1h&to=now', 0, [
    'Evaluation scores arrive as gen_ai.evaluation.result events with the git commit attached',
    'beacon replay scores runs from Tempo and writes the scores back, so quality sits beside latency and cost',
  ]],
  ['/d/beacon-voice?kiosk&from=now-30m&to=now', 0, [
    'Voice agents: where a turn\'s time goes',
    'Speech to text, end of turn, LLM first token, TTS first byte, for LiveKit Agents and Pipecat',
    'Start it with docker compose up, then point your agents at localhost:4318',
  ]],
];

async function walkthrough(browser, traceId) {
  const { dir, file } = await record(browser, { width: 1280, height: 720 }, async (page) => {
    for (const [path, scroll, lines] of STEPS) {
      await open(page, path.replace('TRACE', traceId));
      if (scroll) await page.mouse.wheel(0, scroll);
      for (const line of lines) {
        await caption(page, line);
        await page.waitForTimeout(5200);
      }
    }
  });
  const out = join(ROOT, 'docs/walkthrough.mp4');
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', file, '-c:v', 'libx264', '-preset', 'slow',
    '-crf', '30', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', out]);
  rmSync(dir, { recursive: true, force: true });
}

mkdirSync(join(ROOT, 'assets/screenshots'), { recursive: true });
const browser = await chromium.launch();
try {
  const traceId = await scoredTraceId();
  await screenshots(browser, traceId);
  await shortDemo(browser, traceId);
  await walkthrough(browser, traceId);
} finally {
  await browser.close();
}
console.log('demo assets written');
