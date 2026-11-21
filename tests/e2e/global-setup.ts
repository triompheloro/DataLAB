// SPDX-License-Identifier: AGPL-3.0-or-later
// Once per stack: create the first administrator through the setup-code page of a new
// installation (SCR-SHELL-01, "First run"), as the person who installed it would.
import { randomBytes } from "node:crypto";

import { chromium, type FullConfig } from "@playwright/test";

import { saveAdministrator, savedAdministrator, stackState } from "./state.js";

export default async function globalSetup(config: FullConfig): Promise<void> {
  if (savedAdministrator() !== null) {
    return;
  }
  const { origin, setupCode } = stackState();
  const account = {
    email: `admin-${randomBytes(4).toString("hex")}@example.org`,
    password: `Long and unusual ${randomBytes(12).toString("base64url")}`,
  };
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      ignoreHTTPSErrors: true,
      ...(config.projects[0]?.use ?? {}),
    });
    await page.goto(`${origin}/`);
    await page.locator("#setupCode").fill(setupCode);
    await page.locator("#email").fill(account.email);
    await page.locator("#firstName").fill("Ada");
    await page.locator("#lastName").fill("Admin");
    await page.locator("#password").fill(account.password);
    await page.locator("#password-confirm").fill(account.password);
    await page.locator("#datalab-create-administrator").click();
    await page.getByRole("navigation", { name: "Main navigation" }).waitFor({ timeout: 60_000 });
  } finally {
    await browser.close();
  }
  saveAdministrator(account);
}
