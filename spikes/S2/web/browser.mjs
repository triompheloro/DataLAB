// SPDX-License-Identifier: AGPL-3.0-or-later
// Spike S2 (WP-S2): runs each structure's measure in a fresh Chromium page. The spike directory
// is served by `python3 -m http.server` at S2_BASE; playwright-core is found at PLAYWRIGHT_CORE.
// Run inside the Playwright image (README.md). Disposable code.
import { join } from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

const { chromium } = await import(
  pathToFileURL(join(process.env.PLAYWRIGHT_CORE ?? "", "index.mjs")).href
);
const base = process.env.S2_BASE ?? "http://127.0.0.1:8000";

const browser = await chromium.launch({
  args: ["--enable-precise-memory-info", "--js-flags=--expose-gc --max-old-space-size=8192"],
});
const results = [];
for (const structure of ["blocks-partial", "ops", "blocks", "map"]) {
  const page = await browser.newPage();
  page.on("pageerror", (error) => process.stderr.write(`page error: ${String(error)}\n`));
  await page.goto(`${base}/web/page.html`);
  await page.waitForFunction(() => typeof globalThis.measure === "function");
  try {
    results.push(await page.evaluate((name) => globalThis.measure(name), structure));
  } catch (error) {
    results.push({ structure, error: String(error) });
  }
  await page.close();
}
results.push({ browser: `chromium ${browser.version()}` });
await browser.close();
process.stdout.write(`${JSON.stringify(results, null, 1)}\n`);
