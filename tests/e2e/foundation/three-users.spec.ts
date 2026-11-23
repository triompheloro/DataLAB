// SPDX-License-Identifier: AGPL-3.0-or-later
// Technical story "three users" (WP-M1-33; #126). An administrator does everything on screen:
// - invites an editor and a viewer;
// - adds them to a workspace, then changes a role;
// - shares a folder with the viewer.
// Each user then signs in and sees what their access gives. Last, the administrator deactivates
// the viewer, whose open application stops at once.
import { randomBytes } from "node:crypto";

import { type Browser, expect, type Page, test } from "@playwright/test";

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

interface Invited {
  name: string;
  email: string;
  password: string;
}

/** Invites a user from the Users section; returns the temporary password shown once. */
async function invite(page: Page, name: string): Promise<Invited> {
  const email = `${name.toLowerCase()}-${RUN}@example.org`;
  await page.getByRole("button", { name: "Invite a user" }).click();
  const dialog = page.getByRole("dialog", { name: "Invite a user" });
  await dialog.getByRole("textbox", { name: "Email" }).fill(email);
  await dialog.getByRole("textbox", { name: "Name" }).fill(name);
  // Enter in a field invites: the dialog's button is the form's.
  await dialog.getByRole("textbox", { name: "Name" }).press("Enter");
  const shown = page.getByRole("dialog", { name: `${name} is invited` });
  const password = await shown.getByRole("textbox", { name: "Temporary password" }).inputValue();
  expect(password.length).toBeGreaterThan(11);
  await shown.getByRole("button", { name: "Done" }).click();
  await expect(page.getByRole("status").filter({ hasText: `${name} is invited.` })).toBeVisible();
  return { name, email, password };
}

/** Adds a member of the workspace with a role, from its settings' Members tab. */
async function addMember(page: Page, person: Invited, role: string): Promise<void> {
  const main = page.getByRole("main");
  await main.getByRole("combobox", { name: "Add people or groups" }).click();
  await page.getByRole("option", { name: `${person.name} (${person.email})` }).click();
  await main.getByRole("combobox", { name: "Role", exact: true }).click();
  await page.getByRole("option", { name: role, exact: true }).click();
  await main.getByRole("button", { name: "Add", exact: true }).click();
  await expect(main.getByText(`${person.name} is added.`)).toBeVisible();
}

/** A browser of its own for `person`, signed in for the first time: the temporary password is
 * replaced at the identity server. */
async function firstSignIn(browser: Browser, person: Invited, workspace: string): Promise<Page> {
  const context = await browser.newContext({
    baseURL: ORIGIN,
    ignoreHTTPSErrors: true,
    locale: "en-GB",
    timezoneId: "UTC",
  });
  const page = await context.newPage();
  await page.goto(workspace);
  await page.locator("#username").fill(person.email);
  await page.locator("#password").fill(person.password);
  await page.locator("#kc-login").click();
  const chosen = `Long and unusual ${randomBytes(12).toString("base64url")}`;
  await page.locator("#password-new").fill(chosen);
  await page.locator("#password-confirm").fill(chosen);
  await page.locator("#password-confirm").press("Enter");
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor({ timeout: 30_000 });
  return page;
}

test("three users: invite, add, change a role, share a folder, deactivate [FR-WS-020] [FR-WS-021] [FR-WS-023] [FR-WS-032]", async ({
  page,
  browser,
}) => {
  const seen = await watch(page);
  await page.goto("/");
  await signIn(page, administrator());
  await resetPreferences(page);
  await page.reload();
  const main = page.getByRole("main");

  // The administrator invites the two others.
  await page
    .getByRole("navigation", { name: "Main navigation" })
    .getByRole("link", { name: "Platform administration" })
    .click();
  await expect(page).toHaveURL(/\/admin\/users$/u);
  const editor = await invite(page, `Edda${RUN}`);
  const viewer = await invite(page, `Victor${RUN}`);
  const users = main.getByRole("table", { name: "Users of the platform" });
  const victorRow = users.getByRole("row").filter({ hasText: viewer.email });
  await expect(victorRow.getByRole("cell", { name: "Local" })).toBeVisible();
  await expect(victorRow.getByRole("cell", { name: "Never" })).toBeVisible();
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    expect(await violations(page), scheme).toEqual([]);
  }

  // A workspace with two folders.
  await page.getByRole("button", { name: "New workspace" }).click();
  const create = page.getByRole("dialog", { name: "New workspace" });
  await create.getByRole("textbox", { name: "Name" }).fill(`Three users ${RUN}`);
  await create.getByRole("button", { name: "Create" }).click();
  await expect(page).toHaveURL(/\/w\/[0-9a-f-]{36}$/u);
  const workspace = new URL(page.url()).pathname;
  for (const name of ["Reports", "Private"]) {
    await main.getByRole("button", { name: "New", exact: true }).click();
    await page.getByRole("menuitem", { name: "Folder" }).click();
    const dialog = page.getByRole("dialog", { name: "New folder" });
    await dialog.getByRole("textbox", { name: "Name" }).fill(name);
    await dialog.getByRole("button", { name: "Create" }).click();
    await expect(main.getByRole("link", { name })).toBeVisible();
  }

  // Both join as viewers; Edda becomes an editor.
  await main.getByRole("button", { name: "Workspace settings" }).click();
  await addMember(page, editor, "Viewer");
  await addMember(page, viewer, "Viewer");
  await main.getByRole("combobox", { name: `Role of ${editor.name}` }).click();
  await page.getByRole("option", { name: "Editor", exact: true }).click();
  await expect(main.getByText(`${editor.name} is now Editor.`)).toBeVisible();

  // Victor may edit in Reports only.
  await page.goto(workspace);
  await main.getByRole("button", { name: "Actions for Reports" }).click();
  await page.getByRole("menuitem", { name: "Share" }).click();
  const share = page.getByRole("dialog", { name: "Share “Reports”" });
  await share.getByRole("combobox", { name: "Add people or groups" }).click();
  await page.getByRole("option", { name: viewer.name }).click();
  await share.getByRole("combobox", { name: "Level" }).click();
  await page.getByRole("option", { name: "Can edit" }).click();
  await share.getByRole("button", { name: "Add", exact: true }).click();
  await expect(share.getByText(`${viewer.name} has access.`)).toBeVisible();
  await share.getByRole("button", { name: "Done" }).click();

  // Edda, an editor, creates at the root; she does not administer the workspace.
  const edda = await firstSignIn(browser, editor, workspace);
  const eddaMain = edda.getByRole("main");
  await expect(eddaMain.getByRole("link", { name: "Private" })).toBeVisible();
  await expect(eddaMain.getByRole("button", { name: "New", exact: true })).toBeVisible();
  await expect(eddaMain.getByRole("button", { name: "Workspace settings" })).toHaveCount(0);
  await expect(
    edda.getByRole("navigation", { name: "Main navigation" }).getByRole("link", {
      name: "Platform administration",
    }),
  ).toHaveCount(0);
  await edda.goto("/admin/users");
  await expect(edda.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();

  // Victor, a viewer, sees both folders, creates nothing at the root, and creates in Reports.
  const victor = await firstSignIn(browser, viewer, workspace);
  const victorMain = victor.getByRole("main");
  await expect(victorMain.getByRole("link", { name: "Private" })).toBeVisible();
  await expect(victorMain.getByRole("button", { name: "New", exact: true })).toHaveCount(0);
  await victorMain.getByRole("link", { name: "Reports" }).click();
  await expect(victorMain.getByRole("heading", { level: 1, name: "Reports" })).toBeVisible();
  await expect(victorMain.getByRole("button", { name: "New", exact: true })).toBeVisible();

  // The administrator deactivates Victor after reading what it ends; his page stops at once.
  await page.goto("/admin/users");
  await users.getByRole("button", { name: `Deactivate ${viewer.name}` }).click();
  const confirm = page.getByRole("dialog", { name: `Deactivate ${viewer.name}?` });
  await expect(confirm.getByText(/sessions and API tokens end at once/u)).toBeVisible();
  await confirm.getByRole("button", { name: "Deactivate" }).click();
  await expect(page.getByText(`${viewer.name} is deactivated.`)).toBeVisible();
  await expect(victorRow.getByRole("cell", { name: "Deactivated" })).toBeVisible();
  // His open page says so at once, and its session no longer opens anything.
  await expect(victor.getByRole("heading", { name: "Your session has ended" })).toBeVisible();
  expect(await victor.evaluate(async () => (await fetch("/api/v1/me")).status)).toBe(401);

  expect(seen.requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  expect(await policyViolations(page)).toEqual([]);
  await edda.context().close();
  await victor.context().close();
});
