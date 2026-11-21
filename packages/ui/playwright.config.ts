// SPDX-License-Identifier: AGPL-3.0-or-later
// The gallery in a real browser (WP-M1-15): automatic accessibility rules with colour contrast,
// keyboard, focus, theme switching and visual regression. Run by `just test-visual` in the
// pinned Playwright container, so that screenshots are rendered the same everywhere.
import { defineConfig, devices } from "@playwright/test";

const VITE = "node node_modules/vite/bin/vite.js";

export default defineConfig({
  testDir: "visual",
  outputDir: "../../target/visual/results",
  snapshotPathTemplate: "{testDir}/screenshots/{arg}{ext}",
  fullyParallel: true,
  forbidOnly: true,
  retries: 0,
  workers: 2,
  reporter: [["list"]],
  timeout: 60_000,
  use: {
    baseURL: "http://127.0.0.1:4310",
    viewport: { width: 1280, height: 900 },
    deviceScaleFactor: 1,
    locale: "en-GB",
    timezoneId: "UTC",
    reducedMotion: "reduce",
  },
  expect: {
    // A difference beyond this needs a new reference image in the same pull request
    // (test-strategy.md, "End-to-end").
    toHaveScreenshot: { maxDiffPixelRatio: 0.002, animations: "disabled", caret: "hide" },
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } },
    },
  ],
  webServer: {
    command: `${VITE} build && ${VITE} preview`,
    url: "http://127.0.0.1:4310",
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
