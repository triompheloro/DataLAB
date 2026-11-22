// SPDX-License-Identifier: AGPL-3.0-or-later
// Smoke test of the application shell on the full stack (WP-M1-16, criteria 1, 2, 4 to 8): sign
// in through the identity server, land on the address asked for, use the shell by pointer and by
// keyboard, in both themes, with nothing loaded from elsewhere and no policy violation.
import { expect, test } from "@playwright/test";

import {
  administrator,
  ORIGIN,
  policyViolations,
  resetPreferences,
  signIn,
  violations,
  watch,
} from "./helpers.js";

test("an address opened without a session signs in and comes back to it, with the shell [FR-NAV-005] [NFR-SEC-006]", async ({
  page,
}) => {
  const seen = await watch(page);
  await page.goto("/jobs?view=mine");
  await expect(page).toHaveURL(/\/auth\/realms\/datalab\//u);
  await signIn(page, administrator());
  await expect(page).toHaveURL(`${ORIGIN}/jobs?view=mine`);
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Platform administration" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
  await resetPreferences(page);
  expect(seen.requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  expect(await policyViolations(page)).toEqual([]);
  expect(seen.console.filter((text) => /Content Security Policy/iu.test(text))).toEqual([]);
});

test("the shell has no accessibility violation in either theme and fits 1280 × 720 [NFR-USE-002] [FR-NAV-007] [NFR-USE-003]", async ({
  page,
}) => {
  await page.goto("/");
  await signIn(page, administrator());
  await resetPreferences(page);
  await page.reload();
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor();
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    expect(await violations(page), scheme).toEqual([]);
  }
  const overflow = await page.evaluate(() => ({
    wide: document.documentElement.scrollWidth > document.documentElement.clientWidth,
    tall: document.documentElement.scrollHeight > document.documentElement.clientHeight,
  }));
  expect(overflow).toEqual({ wide: false, tall: false });
  await page.getByRole("button", { name: "Keyboard shortcuts" }).click();
  expect(await violations(page)).toEqual([]);
});

test("keyboard only: sign in, skip link, shortcuts and help panel [FR-NAV-008]", async ({
  page,
}) => {
  await page.goto("/");
  await signIn(page, administrator(), true);
  await resetPreferences(page);
  await page.reload();
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  // Ctrl/Cmd+K opens the search palette; Enter on the query opens the results (SCR-SHELL-04).
  await page.keyboard.press("ControlOrMeta+k");
  const palette = page.getByRole("dialog", { name: "Search" });
  await expect(palette.getByRole("combobox", { name: "Search everything" })).toBeFocused();
  await page.keyboard.type("sales");
  await page.keyboard.press("Enter");
  await expect(palette).toHaveCount(0);
  await expect(page).toHaveURL(`${ORIGIN}/search?q=sales`);
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await page.keyboard.press("?");
  const help = page.getByRole("dialog", { name: "Keyboard shortcuts" });
  await expect(help.getByRole("row")).toHaveCount(5);
  await page.keyboard.press("Escape");
  await expect(help).toHaveCount(0);
  await page.keyboard.press("g");
  await page.keyboard.press("h");
  await expect(page).toHaveURL(`${ORIGIN}/`);
});

test("the language and regional format change at once and stay for the next session [FR-NAV-006] [NFR-USE-004]", async ({
  browser,
}) => {
  const first = await browser.newPage();
  await first.goto("/");
  await signIn(first, administrator());
  await resetPreferences(first);
  await first.reload();
  await first.getByRole("button", { name: /^Ada/u }).click();
  await first.getByRole("menuitem", { name: "Language, theme and density…" }).click();
  await first.getByRole("combobox", { name: "Regional format" }).click();
  await first.getByRole("option", { name: "German (Germany)" }).click();
  await expect(first.getByText("Example: 1.234.567,89 · 31.03.2026")).toBeVisible();
  await first.getByRole("combobox", { name: "Language" }).click();
  await first.getByRole("option", { name: "Français" }).click();
  await expect(first.getByRole("dialog", { name: "Langue, thème et densité" })).toBeVisible();
  await expect(first.getByRole("link", { name: "Accueil" })).toBeVisible();
  await first.context().close();

  const second = await browser.newPage();
  await second.goto("/");
  await signIn(second, administrator());
  await expect(second.getByRole("link", { name: "Accueil" })).toBeVisible();
  await expect(second.locator("html")).toHaveAttribute("lang", "fr");
  await resetPreferences(second);
  await second.context().close();
});

test("a lost connection shows the offline banner, which goes away by itself [NFR-REL-007]", async ({
  page,
  context,
}) => {
  await page.goto("/");
  await signIn(page, administrator());
  await resetPreferences(page);
  await page.reload();
  await page.getByRole("button", { name: /^Ada/u }).click();
  await page.getByRole("menuitem", { name: "Language, theme and density…" }).click();
  await context.setOffline(true);
  // A change that cannot be sent: the request fails, and the banner says why.
  await page.getByRole("radio", { name: "Compact" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByText(/The server cannot be reached/u)).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText(/The server cannot be reached/u)).toHaveCount(0, { timeout: 15_000 });
});
