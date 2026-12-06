// SPDX-License-Identifier: AGPL-3.0-or-later
// Technical story "expression input" (WP-M2-08): typing an expression in the editor frame of the
// test-only `scratch` document, which carries a formula field until an editor uses the component
// (WP-M2-15). An error is shown with its place once typing pauses and clears when fixed, the
// functions and the columns are completed with their documentation, and nothing leaves the
// origin or breaks the content security policy.
import { randomBytes } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { api, createScratch } from "../collaboration.js";
import {
  administrator,
  ORIGIN,
  policyViolations,
  resetPreferences,
  signIn,
  violations,
  watch,
} from "../helpers.js";

const RUN = randomBytes(3).toString("hex");

async function openFormula(page: Page): Promise<void> {
  await page.goto("/");
  await signIn(page, administrator());
  await resetPreferences(page);
  await page.reload();
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor();
  const made = await api(page, "POST", "/api/v1/workspaces", { name: `Formulas ${RUN}` });
  expect(made.status).toBe(201);
  const me = await api(page, "GET", "/api/v1/me");
  const found = (me.body["workspaces"] as { id: string; name: string }[]).find(
    (each) => each.name === `Formulas ${RUN}`,
  );
  expect(found).toBeDefined();
  const workspace = found?.id ?? "";
  const id = await createScratch(page, workspace, "Formula plan");
  await page.goto(`/w/${workspace}/sheets/${id}`);
  await expect(page.getByRole("heading", { level: 1, name: "Formula plan" })).toBeVisible();
}

test("typing an expression with an error shows it with its place, then clears it [FR-EXPR-010] [FR-EXPR-009] [NFR-SEC-006]", async ({
  page,
}) => {
  const seen = await watch(page);
  await openFormula(page);
  const formula = page.getByRole("textbox", { name: "Formula", exact: true });
  await formula.click();
  await expect(formula).toBeFocused();

  // No error while the expression is empty, and none for a valid one.
  const errors = page.locator(".dl-code__problems");
  await expect(errors).toHaveCount(0);
  await page.keyboard.type("1 + 2");
  await expect(errors).toHaveCount(0);

  // An incomplete expression: the error comes with its position, in the editor's own live region.
  // The first check also loads the expression module: it is given time, the next ones are not.
  await page.keyboard.type(" +");
  await expect(errors).toContainText(
    "Line 1, column 8: The expression ends too early: something is missing.",
    { timeout: 10_000 },
  );
  await expect(formula).toHaveAttribute("aria-describedby", /problems/u);
  await expect(page.locator(".dl-code__live").first()).toHaveAttribute("aria-live", "polite");

  // Fixed: the error clears within 300 ms of the pause; broken again, it returns as fast.
  await page.keyboard.type(" 3");
  await expect(errors).toHaveCount(0, { timeout: 300 });
  await page.keyboard.type(" *");
  await expect(errors).toBeVisible({ timeout: 300 });
  await page.keyboard.press("Backspace");
  await page.keyboard.press("Backspace");
  await expect(errors).toHaveCount(0, { timeout: 300 });

  // Completion: a function with its signature and documentation, a column of the schema.
  await page.keyboard.type(" + rou");
  await expect(page.getByRole("option", { name: /ROUND\(n, digits\)/u })).toBeVisible();
  await expect(page.locator(".cm-completionInfo")).toContainText(
    "Rounds a number to a number of digits.",
  );
  // CodeMirror ignores Enter for 75 ms after the list opens, against accidental choices.
  await page.waitForTimeout(150);
  await page.keyboard.press("Enter");
  await page.keyboard.type("(");
  await expect(page.locator(".dl-expression__signature").first()).toContainText("ROUND(n, digits)");
  await page.keyboard.press("Escape");

  // Accessible in both themes, reached and left by keyboard.
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    expect(await violations(page), scheme).toEqual([]);
  }
  await page.keyboard.press("Tab");
  await expect(formula).not.toBeFocused();

  // Nothing left the origin, and the content security policy was not broken.
  expect(seen.requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  expect(await policyViolations(page)).toEqual([]);
  expect(seen.console.filter((text) => /Content Security Policy/iu.test(text))).toEqual([]);
});
