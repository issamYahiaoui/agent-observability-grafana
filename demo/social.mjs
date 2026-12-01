// Renders assets/social.png (1280x640) from the dark banner, for the repository's social preview.
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const ROOT = new URL('..', import.meta.url).pathname;
const banner = readFileSync(`${ROOT}assets/banner-dark.svg`, 'utf8');
const html = `<html><body style="margin:0;width:1280px;height:640px;background:#0d1117;display:flex;
  flex-direction:column;justify-content:center;font-family:Inter,system-ui,sans-serif">
  ${banner}
  <p style="color:#9198a1;font-size:28px;margin:24px 96px 0">Claude Agent SDK · OpenAI Agents · LangGraph · Pydantic AI ·
  Vercel AI SDK · LiveKit Agents · Pipecat</p></body></html>`;
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 640 } });
await page.setContent(html);
await page.screenshot({ path: `${ROOT}assets/social.png` });
await browser.close();
