// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

import { expect, type Page } from "@playwright/test";

import { type Account, savedAdministrator } from "./state.js";

const AXE = createRequire(import.meta.url).resolve("axe-core/axe.min.js");
export const ORIGIN = "https://localhost";

declare global {
  interface Window {
    axe: {
      run: (
        context: Document,
        options: object,
      ) => Promise<{ violations: { id: string; nodes: { target: string[] }[] }[] }>;
    };
    policyViolations: string[];
  }
}

export function administrator(): Account {
  const found = savedAdministrator();
  if (found === null) {
    throw new Error("The global set-up created no administrator.");
  }
  return found;
}

/** Record what the page asks for, and every content security policy violation it reports. */
export async function watch(page: Page): Promise<{ requests: string[]; console: string[] }> {
  const requests: string[] = [];
  const console: string[] = [];
  page.on("request", (request) => requests.push(request.url()));
  page.on("console", (message) => {
    if (message.type() === "error") {
      console.push(message.text());
    }
  });
  await page.addInitScript(() => {
    window.policyViolations = [];
    document.addEventListener("securitypolicyviolation", (event) => {
      window.policyViolations.push(`${event.violatedDirective} ${event.blockedURI}`);
    });
  });
  return { requests, console };
}

/** Sign in on the identity server's page, with the pointer or with the keyboard only. */
export async function signIn(page: Page, account: Account, keyboard = false): Promise<void> {
  const email = page.locator("#username");
  await email.waitFor();
  if (keyboard) {
    await email.focus();
    await page.keyboard.type(account.email);
    await page.keyboard.press("Tab");
    await expect(page.locator("#password")).toBeFocused();
    await page.keyboard.type(account.password);
    await page.keyboard.press("Enter");
  } else {
    await email.fill(account.email);
    await page.locator("#password").fill(account.password);
    await page.locator("#kc-login").click();
  }
  await page
    .getByRole("button", { name: "Keyboard shortcuts" })
    .or(page.getByRole("button", { name: "Raccourcis clavier" }))
    .waitFor();
}

/** The user's preferences back to their defaults, through the API as the page calls it. */
export async function resetPreferences(page: Page): Promise<void> {
  const status = await page.evaluate(async () => {
    const token = /(?:^|; )__Host-dl_csrf=([^;]*)/u.exec(document.cookie)?.[1] ?? "";
    const answer = await fetch("/api/v1/me", {
      method: "PATCH",
      headers: { "Content-Type": "application/json", "X-DL-CSRF": decodeURIComponent(token) },
      body: JSON.stringify({ language: null, regional_format: null, theme: null, density: null }),
    });
    return answer.status;
  });
  expect(status).toBe(200);
}

/** The automatic WCAG 2.2 AA rules, colour contrast included. */
export async function violations(page: Page): Promise<string[]> {
  // Evaluated through the browser's debugging protocol: a script tag would be refused by the
  // application's content security policy, which this suite checks is enforced.
  if (!(await page.evaluate(() => "axe" in window))) {
    await page.evaluate(readFileSync(AXE, "utf-8"));
  }
  const result = await page.evaluate(() =>
    window.axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    }),
  );
  return result.violations.map(
    (violation) =>
      `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(", ")}`,
  );
}

/** What the page reported as blocked by its content security policy. */
export function policyViolations(page: Page): Promise<string[]> {
  return page.evaluate(() => window.policyViolations);
}
