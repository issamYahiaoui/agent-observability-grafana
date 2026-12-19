// Drives the built playground in Chromium: the default example, one edited input, a broken
// input, and a phone-width layout in both themes.
// Usage: node tests/site/playground.mjs [site/dist]   (needs playwright; run `make site` first)
import assert from "node:assert/strict";
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join, normalize, resolve } from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const root = resolve(process.argv[2] ?? "site/dist");
const types = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
  ".json": "application/json", ".wasm": "application/wasm", ".svg": "image/svg+xml", ".woff2": "font/woff2" };

const server = createServer((req, res) => {
  let path = join(root, normalize(decodeURIComponent(new URL(req.url, "http://x").pathname)));
  if (existsSync(path) && statSync(path).isDirectory()) path = join(path, "index.html");
  if (!path.startsWith(root) || !existsSync(path)) {
    res.writeHead(404).end("not found");
    return;
  }
  res.writeHead(200, { "content-type": types[extname(path)] ?? "application/octet-stream" });
  createReadStream(path).pipe(res);
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const base = `http://127.0.0.1:${server.address().port}`;

const browser = await chromium.launch();
const failures = [];
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on("pageerror", (error) => failures.push(error.message));
  const started = Date.now();
  await page.goto(`${base}/playground/`);

  // The default example shows a result at once, then again from live Python.
  await page.locator("#result .state.ok", { hasText: "Conforms" }).waitFor();
  await page.getByText(/Checked live in your browser by Beacon/).waitFor({ timeout: 60000 });
  console.log(`live after ${Date.now() - started} ms`);
  assert.equal(await page.locator("#result .state").first().textContent(), "Conforms");
  assert.match(await page.locator("#result").textContent(), /No problems in this run/);
  assert.match(await page.locator("#result").textContent(), /invoke_agent/);

  // An edited input: rename the tool span so its name no longer matches gen_ai.tool.name.
  const text = await page.locator("#otlp").inputValue();
  await page.locator("#otlp").fill(text.replace('"execute_tool get_weather"', '"get weather"'));
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await page.locator("#result .state.fail").waitFor();
  assert.match(await page.locator("#result").textContent(), /span-name.*expected 'execute_tool get_weather'/);
  assert.match(await page.locator("#result .meta").first().textContent(), /Your edited input/);

  // A run stuck in a loop shows its finding, and no longer does once the calls differ.
  await page.getByRole("button", { name: "Run stuck in a loop" }).click();
  await page.locator("#result .state.warn", { hasText: "1 problem in this run" }).waitFor();
  assert.match(await page.locator("#result").textContent(), /get_weather called 4 times with the same arguments/);
  assert.match(await page.locator("#result .meta").first().textContent(), /repeating its tool call/);
  let n = 0;
  const looping = await page.locator("#otlp").inputValue();
  await page.locator("#otlp").fill(looping.replace(/\{\\"city\\":\\"a\\"\}/g, () => `{\\"city\\":\\"${n++}\\"}`));
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await page.locator("#result .state.ok", { hasText: "No problems in this run" }).waitFor();

  // The raw SDK output before Beacon's rules fails, and says why.
  // The previous result is also a failure, so wait for this preset's own result to replace it.
  await page.getByRole("button", { name: "Same run, before Beacon" }).click();
  await page.locator("#result .meta", { hasText: /as the SDK exported it/ }).first().waitFor();
  await page.locator("#result .state.fail").waitFor();
  assert.match(await page.locator("#result").textContent(), /foreign-attribute/);

  // Broken input gives a readable error, not a traceback.
  await page.locator("#otlp").fill("{ not json");
  await page.keyboard.press("Control+Enter");
  await page.locator("#result .out.error").waitFor();
  assert.match(await page.locator("#result .out.error").textContent(), /Not valid JSON/);

  // Phone width, both themes: no sideways scroll.
  for (const theme of ["dark", "light"]) {
    const phone = await browser.newPage({ viewport: { width: 375, height: 800 } });
    await phone.goto(`${base}/playground/`);
    if (theme === "light") await phone.getByRole("button", { name: "Light theme" }).click();
    await phone.locator("#result .state.ok", { hasText: "Conforms" }).waitFor();
    const overflow = await phone.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `${theme} theme scrolls sideways by ${overflow}px at 375px`);
    await phone.close();
  }
  assert.deepEqual(failures, []);
  console.log("playground test passed");
} finally {
  await browser.close();
  server.close();
}
