// SPDX-License-Identifier: AGPL-3.0-or-later
// US-011, the installation part (WP-M1-24): on a machine that has just had DataLab installed by
// the operator tool, the person who installed it
// - opens the address and is asked to create the first administrator, with the setup code the
//   installer printed;
// - signs in with that account, creates a workspace and invites a second user;
// - and the second user signs in with the temporary password, chooses their own and reaches the
//   workspace they were added to.
// Nothing is requested from another origin. The first administrator is created once per stack,
// by the keyboard alone (the only way to run that step twice would be a second installation); the
// rest of the story runs with the pointer and again with the keyboard alone.
//
// The "installation" project of the configuration runs this file before every other story: the
// stories that follow sign in as the administrator it creates (tests/e2e/state.ts).
import { randomBytes } from "node:crypto";

import { type Browser, expect, type Locator, type Page, test } from "@playwright/test";

import {
  administrator,
  ORIGIN,
  policyViolations,
  resetPreferences,
  signIn,
  violations,
  watch,
} from "./helpers.js";
import { saveAdministrator, savedAdministrator, stackState } from "./state.js";

const RUN = randomBytes(3).toString("hex");
const WORKSPACE = /^https:\/\/localhost\/w\/[0-9a-f-]{36}$/u;

test.describe.configure({ mode: "serial" });

/** Presses `key` until `target` has the focus, at most `limit` times. */
async function reach(page: Page, target: Locator, key: string, limit = 25): Promise<void> {
  for (let pressed = 0; pressed < limit; pressed += 1) {
    if (await target.evaluate((element) => element === document.activeElement)) {
      return;
    }
    await page.keyboard.press(key);
  }
  await expect(target).toBeFocused();
}

/** Activates `target`: a click, or the Enter key on it when only the keyboard is used. */
async function activate(page: Page, target: Locator, keyboard: boolean): Promise<void> {
  if (keyboard) {
    await target.focus();
    await page.keyboard.press("Enter");
  } else {
    await target.click();
  }
}

/** Types into a field: filled, or typed after the focus is moved to it by the keyboard. */
async function enter(page: Page, field: Locator, text: string, keyboard: boolean): Promise<void> {
  if (keyboard) {
    await field.focus();
    await page.keyboard.type(text);
  } else {
    await field.fill(text);
  }
}

test("the setup code creates the first administrator, by keyboard alone [US-011] [NFR-SEC-035] [NFR-OPS-001] [FR-WS-082]", async ({
  page,
}) => {
  const seen = await watch(page);
  await page.goto("/");

  if (savedAdministrator() !== null) {
    // A stack kept from an earlier run: its first administrator exists, and the page offers no
    // way to create another one. The story below needs a new installation (`just test-e2e`).
    await expect(page.locator("#username")).toBeVisible();
    await expect(page.locator("#setupCode")).toHaveCount(0);
    test.info().annotations.push({
      type: "reused stack",
      description: "The first administrator exists: the page offers no setup code.",
    });
    return;
  }

  // The address of a fresh installation asks for the first administrator, and for nothing else.
  await expect(page.locator("#setupCode")).toBeVisible();
  await expect(page.locator("#username")).toHaveCount(0);
  const { setupCode } = stackState();
  const account = {
    email: `admin-${randomBytes(4).toString("hex")}@example.org`,
    password: `Long and unusual ${randomBytes(12).toString("base64url")}`,
  };
  const fields: [string, string][] = [
    ["#setupCode", setupCode],
    ["#email", account.email],
    ["#firstName", "Ada"],
    ["#lastName", "Admin"],
    ["#password", account.password],
    ["#password-confirm", account.password],
  ];
  // Tab moves from field to field in the order of the page (a button that shows the password
  // sits between the two password fields).
  await page.locator("#setupCode").focus();
  for (const [selector, text] of fields) {
    await reach(page, page.locator(selector), "Tab");
    await page.keyboard.type(text);
  }
  await page.keyboard.press("Enter");
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor({ timeout: 60_000 });
  saveAdministrator(account);

  // The page it lands on is the application, in both themes, and the setup code is spent.
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    expect(await violations(page), scheme).toEqual([]);
  }
  expect(seen.requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  expect(await policyViolations(page)).toEqual([]);
  const other = await page.context().browser()?.newContext({ ignoreHTTPSErrors: true });
  const again = await other?.newPage();
  await again?.goto(`${ORIGIN}/`);
  await expect(again?.locator("#setupCode") ?? page.locator("#nothing")).toHaveCount(0);
  await other?.close();
});

interface Invited {
  name: string;
  email: string;
  password: string;
}

/** Invites a user from the Users section; returns the temporary password shown once. */
async function invite(page: Page, name: string, keyboard: boolean): Promise<Invited> {
  const email = `${name.toLowerCase()}-${RUN}@example.org`;
  await activate(page, page.getByRole("button", { name: "Invite a user" }), keyboard);
  const dialog = page.getByRole("dialog", { name: "Invite a user" });
  await enter(page, dialog.getByRole("textbox", { name: "Email" }), email, keyboard);
  if (keyboard) {
    await page.keyboard.press("Tab");
    await expect(dialog.getByRole("textbox", { name: "Name" })).toBeFocused();
    await page.keyboard.type(name);
    await page.keyboard.press("Enter");
  } else {
    await dialog.getByRole("textbox", { name: "Name" }).fill(name);
    await dialog.getByRole("button", { name: "Invite" }).click();
  }
  const shown = page.getByRole("dialog", { name: `${name} is invited` });
  const password = await shown.getByRole("textbox", { name: "Temporary password" }).inputValue();
  expect(password.length).toBeGreaterThan(11);
  await activate(page, shown.getByRole("button", { name: "Done" }), keyboard);
  await expect(page.getByRole("status").filter({ hasText: `${name} is invited.` })).toBeVisible();
  return { name, email, password };
}

/** Adds the person to the workspace as a viewer, from the Members tab of its settings. */
async function addMember(page: Page, person: Invited, keyboard: boolean): Promise<void> {
  const main = page.getByRole("main");
  const picker = main.getByRole("combobox", { name: "Add people or groups" });
  if (keyboard) {
    // The arrow opens the list of a searchable choice; typing narrows it; Enter takes the first.
    await picker.focus();
    await page.keyboard.press("ArrowDown");
    await page.keyboard.type(person.email);
    await expect(
      page.getByRole("option", { name: `${person.name} (${person.email})` }),
    ).toBeVisible();
    await page.keyboard.press("Enter");
    await reach(page, main.getByRole("button", { name: "Add", exact: true }), "Tab");
    await page.keyboard.press("Enter");
  } else {
    await picker.click();
    await page.getByRole("option", { name: `${person.name} (${person.email})` }).click();
    await main.getByRole("button", { name: "Add", exact: true }).click();
  }
  await expect(main.getByText(`${person.name} is added.`)).toBeVisible();
}

/** A browser of its own for `person`, signed in for the first time: the temporary password is
 * replaced at the identity server. */
async function firstSignIn(browser: Browser, person: Invited, address: string): Promise<Page> {
  const context = await browser.newContext({
    baseURL: ORIGIN,
    ignoreHTTPSErrors: true,
    locale: "en-GB",
    timezoneId: "UTC",
  });
  const page = await context.newPage();
  await page.goto(address);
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

/** The story after the first administrator exists, with the pointer or with the keyboard alone. */
async function story(page: Page, browser: Browser, keyboard: boolean): Promise<void> {
  const label = keyboard ? "keyboard" : "pointer";
  const seen = await watch(page);
  await page.goto("/");
  await signIn(page, administrator(), keyboard);
  await resetPreferences(page);
  await page.reload();
  const main = page.getByRole("main");

  // A workspace.
  await activate(page, page.getByRole("button", { name: "New workspace" }), keyboard);
  const create = page.getByRole("dialog", { name: "New workspace" });
  await expect(create.getByRole("textbox", { name: "Name" })).toBeVisible();
  const title = `Installed ${label} ${RUN}`;
  if (keyboard) {
    await expect(create.getByRole("textbox", { name: "Name" })).toBeFocused();
    await page.keyboard.type(title);
    await page.keyboard.press("Enter");
  } else {
    await create.getByRole("textbox", { name: "Name" }).fill(title);
    await create.getByRole("button", { name: "Create" }).click();
  }
  await expect(page).toHaveURL(WORKSPACE);
  await expect(main.getByRole("heading", { level: 1, name: title })).toBeVisible();
  const workspace = new URL(page.url()).pathname;

  // A second user, invited from the administration area.
  const navigation = page.getByRole("navigation", { name: "Main navigation" });
  await activate(page, navigation.getByRole("link", { name: "Platform administration" }), keyboard);
  await expect(page).toHaveURL(/\/admin\/users$/u);
  const second = await invite(page, `Second${label}${RUN}`, keyboard);
  const users = main.getByRole("table", { name: "Users of the platform" });
  await expect(users.getByRole("row").filter({ hasText: second.email })).toBeVisible();

  // The second user joins the workspace.
  await page.goto(workspace);
  await activate(page, main.getByRole("button", { name: "Workspace settings" }), keyboard);
  await addMember(page, second, keyboard);

  // They sign in with the temporary password, choose their own, and find the workspace.
  const guest = await firstSignIn(browser, second, workspace);
  await expect(
    guest.getByRole("main").getByRole("heading", { level: 1, name: title }),
  ).toBeVisible();
  expect(await violations(guest)).toEqual([]);
  await guest.context().close();

  expect(seen.requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  expect(await policyViolations(page)).toEqual([]);
}

test("sign in, create a workspace, invite a second user with the pointer [US-011] [FR-WS-020] [FR-WS-023]", async ({
  page,
  browser,
}) => {
  await story(page, browser, false);
});

test("sign in, create a workspace, invite a second user by keyboard alone [US-011] [FR-WS-020] [FR-WS-023] [FR-NAV-008]", async ({
  page,
  browser,
}) => {
  await story(page, browser, true);
});
