// Generates every demo asset from a running stack with message text
// (`BEACON_CAPTURE_CONTENT=true docker compose up`, a few minutes of sample data):
//   assets/screenshots/<screen>-{dark,light}.png  screenshots in both Grafana themes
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

const APP = '/a/issamyahiaoui-beacon-app';

/** The latest run that got stuck in a loop, from the one recording whose whole text was captured. */
async function loopingTraceId() {
  const params = new URLSearchParams({
    query: '{service_name="beacon-findings"} | rule="repeated_tool_call" | agent="weather_agent"',
    limit: '1',
    direction: 'backward',
    start: String(BigInt(Date.now() - 3_600_000) * 1_000_000n),
  });
  const res = await fetch(`${GRAFANA}/api/datasources/proxy/uid/loki/loki/api/v1/query_range?${params}`);
  const [found] = (await res.json()).data.result;
  if (!found) throw new Error('no looping run yet: let the sample data run for a few minutes');
  return found.stream.trace_id;
}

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
        padding: '12px 22px', borderRadius: '10px', border: '1px solid rgba(255,255,255,.35)', maxWidth: '80%',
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

async function screenshots(browser, traceId, loop) {
  const shots = {
    conversations: `${APP}/conversations?kiosk&from=now-30m&to=now`,
    conversation: `${APP}/conversation?kiosk&trace=${loop}&from=now-1h&to=now`,
    agents: `${APP}/agents?kiosk&from=now-30m&to=now`,
    tools: `${APP}/tools?kiosk&from=now-30m&to=now`,
    'agent-overview': '/d/beacon-overview?kiosk&from=now-30m&to=now',
    'run-drilldown': `/d/beacon-run?kiosk&var-trace_id=${traceId}&from=now-1h&to=now`,
    'eval-scores': '/d/beacon-evals?kiosk&from=now-1h&to=now',
    'voice-latency': '/d/beacon-voice?kiosk&from=now-30m&to=now',
  };
  await Promise.all(THEMES.map(async (theme) => {
    const page = await browser.newPage({ viewport: VIEW, deviceScaleFactor: 2 });
    for (const [name, path] of Object.entries(shots)) {
      await open(page, `${path}&theme=${theme}`);
      await page.screenshot({ path: join(ROOT, 'assets/screenshots', `${name}-${theme}.png`) });
    }
    await page.close();
  }));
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

async function shortDemo(browser, loop) {
  const { dir, file } = await record(browser, { width: 1280, height: 720 }, async (page) => {
    await open(page, `${APP}/conversations?kiosk&from=now-30m&to=now`);
    await caption(page, 'Every conversation your agents had, whatever SDK they use');
    await page.waitForTimeout(4500);
    await open(page, `${APP}/conversation?kiosk&trace=${loop}&from=now-1h&to=now`);
    await caption(page, 'Open one: Beacon says the agent is stuck in a loop');
    await page.waitForTimeout(4500);
    await page.getByText('Go to the step').first().click();
    await caption(page, 'Go to the step: the same tool call, with the same arguments, again');
    await page.waitForTimeout(4500);
    await open(page, `${APP}/agents?kiosk&from=now-30m&to=now`);
    await caption(page, 'Did the last prompt change make it worse? Compare agent versions');
    await page.waitForTimeout(4000);
    await open(page, '/d/beacon-overview?kiosk&from=now-30m&to=now');
    await caption(page, 'And the totals: runs, tokens, cost and tool errors across SDKs');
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
  [`${APP}/conversations?kiosk&from=now-30m&to=now`, 0, [
    'Beacon: see what your AI agents said and did, inside your own Grafana',
    'Every conversation, from any SDK: its agent, runs, tokens, cost, errors and findings',
  ]],
  [`${APP}/conversation?kiosk&trace=LOOP&from=now-1h&to=now`, 0, [
    'One conversation: the system prompt, the question, each tool call and each model call',
    'Beacon checked this run and found a loop: one tool, the same arguments, five times',
    'The command under the warning turns this run into a test that fails until the agent is fixed',
  ]],
  [`${APP}/conversation?kiosk&trace=LOOP&from=now-1h&to=now`, 500, [
    'Message text is kept only when you ask for it, in your own Loki',
  ]],
  [`${APP}/agents?kiosk&from=now-30m&to=now`, 0, [
    'Agents by version: a changed system prompt is a new version, with its own error rate and cost',
  ]],
  ['/d/beacon-overview?kiosk&from=now-30m&to=now', 0, [
    'The dashboards show the totals, on OpenTelemetry GenAI names only, so every SDK lands on them',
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

async function walkthrough(browser, traceId, loop) {
  const { dir, file } = await record(browser, { width: 1280, height: 720 }, async (page) => {
    for (const [path, scroll, lines] of STEPS) {
      await open(page, path.replace('TRACE', traceId).replace('LOOP', loop));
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
  const loop = await loopingTraceId();
  await screenshots(browser, traceId, loop);
  await Promise.all([shortDemo(browser, loop), walkthrough(browser, traceId, loop)]);
} finally {
  await browser.close();
}
console.log('demo assets written');
