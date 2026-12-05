// SPDX-License-Identifier: AGPL-3.0-or-later
// The end-to-end suite (test-strategy.md, "End-to-end"; WP-M1-16, criterion 8; #85, decision 13):
// one file per story, against the stack that `just test-e2e` installs (tests/e2e/stack.py), in
// the pinned Playwright container on the host's network.
import { defineConfig, devices } from "@playwright/test";

const INSTALLATION = "US-011-installation.spec.ts";

export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.ts",
  outputDir: "../../target/e2e/results",
  fullyParallel: false,
  forbidOnly: true,
  retries: 0,
  workers: 1,
  reporter: [["list"], ["junit", { outputFile: "../../target/test-results/e2e.xml" }]],
  timeout: 120_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: "https://localhost",
    // The installation's own authority signs the certificate; the browser is not told about it.
    ignoreHTTPSErrors: true,
    // The width and height the shell must be usable at (NFR-USE-003; criterion 6).
    viewport: { width: 1280, height: 720 },
    locale: "en-GB",
    timezoneId: "UTC",
    reducedMotion: "reduce",
    trace: "retain-on-failure",
  },
  projects: [
    // The installation story (US-011) runs first: it creates the first administrator through the
    // setup-code page of the new installation, and every other story signs in as that account.
    {
      name: "installation",
      testMatch: INSTALLATION,
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 720 } },
    },
    ...[
      { name: "chromium", device: devices["Desktop Chrome"] },
      { name: "firefox", device: devices["Desktop Firefox"] },
      { name: "webkit", device: devices["Desktop Safari"] },
    ].map(({ name, device }) => ({
      name,
      testIgnore: INSTALLATION,
      dependencies: ["installation"],
      use: { ...device, viewport: { width: 1280, height: 720 } },
    })),
  ],
});
