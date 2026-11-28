// SPDX-License-Identifier: AGPL-3.0-or-later
// Technical story "simultaneous editing" (WP-M1-39; US-009, its M1 part), on a document of the
// test-only `scratch` kind in the editor frame. Two people, each in a browser of their own:
// - see each other's changes without reloading, each other's avatar and selection;
// - undo only their own change;
// - edit with the network cut, then converge on reconnection, or close the browser first;
// - lose their permission during the session: the editor turns read-only and keeps what was
//   not sent, for copy.
import { randomBytes } from "node:crypto";

import { type BrowserContext, expect, type Page, test } from "@playwright/test";

import {
  api,
  changeRole,
  copyKept,
  createScratch,
  cuttable,
  firstSignIn,
  invite,
  newContext,
  type Person,
} from "../collaboration.js";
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
const ADA = "Ada Admin";
const BOB = `Bob ${RUN}`;

test.describe.configure({ mode: "serial" });

let workspace = "";
let adaContext: BrowserContext;
let bobContext: BrowserContext;
let bob: Person;
let admin: Page;

test.beforeAll(async ({ browser }) => {
  adaContext = await newContext(browser);
  const page = await adaContext.newPage();
  admin = page;
  await page.goto("/");
  await signIn(page, administrator());
  await resetPreferences(page);
  await page.reload();
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor();
  const made = await api(page, "POST", "/api/v1/workspaces", { name: `Editing ${RUN}` });
  expect(made.status).toBe(201);
  const me = await api(page, "GET", "/api/v1/me");
  const found = (me.body["workspaces"] as { id: string; name: string }[]).find(
    (each) => each.name === `Editing ${RUN}`,
  );
  expect(found).toBeDefined();
  workspace = found?.id ?? "";
  bob = await invite(page, workspace, BOB, "editor");
  bobContext = (await firstSignIn(browser, bob, `/w/${workspace}`)).context;
});

test.afterAll(async () => {
  await adaContext.close();
  await bobContext.close();
});

/** Opens the document in a new page of `context`; the editor is ready when its form shows. */
async function open(
  context: BrowserContext,
  id: string,
  name: string,
  prepare?: (page: Page) => Promise<void>,
): Promise<Page> {
  const page = await context.newPage();
  await prepare?.(page);
  await page.goto(`/w/${workspace}/sheets/${id}`);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "New item" })).toBeVisible();
  return page;
}

async function add(page: Page, text: string): Promise<void> {
  const field = page.getByRole("textbox", { name: "New item" });
  await field.fill(text);
  await field.press("Enter");
  await expect(page.getByRole("textbox", { name: `Text of ${text}` })).toBeVisible();
}

const item = (page: Page, text: string) => page.getByRole("textbox", { name: `Text of ${text}` });
const saveState = (page: Page) => page.getByRole("group", { name: "Document" }).getByRole("status");

test("two browsers see each other's changes, avatar and selection [FR-COLLAB-004] [FR-COLLAB-003]", async () => {
  const id = await createScratch(admin, workspace, "Shared plan");
  let seen = { requests: [] as string[], console: [] as string[] };
  const first = await open(adaContext, id, "Shared plan", async (page) => {
    seen = await watch(page);
  });
  const second = await open(bobContext, id, "Shared plan");

  // Each sees the other's avatar.
  await expect(
    first.getByRole("list", { name: "People here" }).getByRole("button", { name: BOB }),
  ).toBeVisible();
  await expect(
    second.getByRole("list", { name: "People here" }).getByRole("button", { name: ADA }),
  ).toBeVisible();

  // A change shows in the other browser without reloading.
  await add(first, "Write the plan");
  await expect(item(second, "Write the plan")).toBeVisible();
  await expect(saveState(first)).toHaveText("Saved");

  // What the other has selected.
  await item(second, "Write the plan").focus();
  await expect(first.getByText(`Selected by ${BOB}`)).toBeVisible();
  await expect(second.getByText(`Selected by ${BOB}`)).toHaveCount(0);
  await item(first, "Write the plan").focus();
  await expect(second.getByText(`Selected by ${ADA}`)).toBeVisible();

  for (const page of [first, second]) {
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      expect(await violations(page), scheme).toEqual([]);
    }
  }
  expect(seen.requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  expect(await policyViolations(first)).toEqual([]);
  await first.close();
  await second.close();
});

test("undo reverts only the user's own last change [FR-COLLAB-005]", async () => {
  const id = await createScratch(admin, workspace, "Undo plan");
  const first = await open(adaContext, id, "Undo plan");
  const second = await open(bobContext, id, "Undo plan");
  await add(first, "Ada's item");
  await expect(item(second, "Ada's item")).toBeVisible();
  await add(second, "Bob's item");
  await expect(item(first, "Bob's item")).toBeVisible();

  await first.getByRole("button", { name: "Undo" }).click();
  await expect(item(first, "Ada's item")).toHaveCount(0);
  await expect(item(second, "Ada's item")).toHaveCount(0);
  await expect(item(first, "Bob's item")).toBeVisible();
  await expect(item(second, "Bob's item")).toBeVisible();

  // Bob's undo takes back Bob's change only; Ada has nothing left of hers to lose.
  await second.getByRole("button", { name: "Undo" }).click();
  await expect(item(first, "Bob's item")).toHaveCount(0);
  await first.getByRole("button", { name: "Redo" }).click();
  await expect(item(second, "Ada's item")).toBeVisible();
  await first.close();
  await second.close();
});

test("editing continues offline and both browsers converge on reconnection [FR-COLLAB-006]", async () => {
  const id = await createScratch(admin, workspace, "Offline plan");
  const first = await open(adaContext, id, "Offline plan");
  let network = { cut: async () => undefined, restore: async () => undefined } as Awaited<
    ReturnType<typeof cuttable>
  >;
  const second = await open(bobContext, id, "Offline plan", async (page) => {
    network = await cuttable(page);
  });
  await add(first, "Before the cut");
  await expect(item(second, "Before the cut")).toBeVisible();

  await network.cut();
  await expect(saveState(second)).toHaveText("Offline — changes kept");
  await expect(second.getByText(/You are offline\. Your changes are kept/u)).toBeVisible();
  // The user keeps editing, and so does the other.
  await add(second, "Typed offline");
  await add(first, "Typed meanwhile");
  await expect(item(first, "Typed offline")).toHaveCount(0);

  await network.restore();
  await expect(item(first, "Typed offline")).toBeVisible({ timeout: 45_000 });
  await expect(item(second, "Typed meanwhile")).toBeVisible({ timeout: 45_000 });
  await expect(saveState(second)).toHaveText("Saved", { timeout: 45_000 });
  for (const text of ["Before the cut", "Typed offline", "Typed meanwhile"]) {
    await expect(item(first, text)).toBeVisible();
    await expect(item(second, text)).toBeVisible();
  }
  await first.close();
  await second.close();
});

test("changes made offline survive closing the browser [FR-COLLAB-006]", async () => {
  const id = await createScratch(admin, workspace, "Kept plan");
  const first = await open(adaContext, id, "Kept plan");
  let network = { cut: async () => undefined, restore: async () => undefined } as Awaited<
    ReturnType<typeof cuttable>
  >;
  const second = await open(bobContext, id, "Kept plan", async (page) => {
    network = await cuttable(page);
  });
  await network.cut();
  await expect(saveState(second)).toHaveText("Offline — changes kept");
  await add(second, "Kept on this device");
  await copyKept(second);
  await second.close();
  await network.restore();

  // The browser opens the document again: what was typed is there before the server is asked, and
  // reaches the other browser.
  const reopened = await open(bobContext, id, "Kept plan");
  await expect(item(reopened, "Kept on this device")).toBeVisible();
  await expect(item(first, "Kept on this device")).toBeVisible({ timeout: 45_000 });
  await expect(saveState(reopened)).toHaveText("Saved", { timeout: 45_000 });
  await first.close();
  await reopened.close();
});

test("a permission removed during the session makes the editor read-only and keeps what was not sent [FR-COLLAB-006]", async () => {
  const id = await createScratch(admin, workspace, "Revoked plan");
  const first = await open(adaContext, id, "Revoked plan");
  let network = { cut: async () => undefined, restore: async () => undefined } as Awaited<
    ReturnType<typeof cuttable>
  >;
  const second = await open(bobContext, id, "Revoked plan", async (page) => {
    network = await cuttable(page);
  });
  await add(first, "Settled");
  await expect(item(second, "Settled")).toBeVisible();

  // Bob is cut off and writes; then the administrator takes his right to edit away.
  await network.cut();
  await expect(saveState(second)).toHaveText("Offline — changes kept");
  await add(second, "Never sent");
  await changeRole(admin, workspace, bob, "viewer");
  await network.restore();

  await expect(second.getByText(/You can no longer edit this document/u)).toBeVisible({
    timeout: 45_000,
  });
  await expect(second.getByRole("textbox", { name: "New item" })).toHaveAttribute("readonly", "");
  await expect(second.getByRole("button", { name: "Add item" })).toBeDisabled();
  // Not silently dropped: still shown, still there for copy; and not sent.
  await expect(item(second, "Never sent")).toBeVisible();
  await second.getByRole("button", { name: "Copy unsent changes" }).click();
  await expect(second.getByText("Unsent changes copied.")).toBeVisible();
  const copied = await second.evaluate(() => navigator.clipboard.readText());
  expect(copied.length).toBeGreaterThan(8);
  await expect(item(first, "Never sent")).toHaveCount(0);
  await expect(item(first, "Settled")).toBeVisible();

  for (const scheme of ["light", "dark"] as const) {
    await second.emulateMedia({ colorScheme: scheme });
    expect(await violations(second), scheme).toEqual([]);
  }
  await changeRole(admin, workspace, bob, "editor");
  await first.close();
  await second.close();
});

test("a permission removed while connected turns the editor read-only at once [FR-COLLAB-006]", async () => {
  const id = await createScratch(admin, workspace, "Revoked live");
  const second = await open(bobContext, id, "Revoked live");
  await add(second, "Mine");
  await expect(saveState(second)).toHaveText("Saved");
  await changeRole(admin, workspace, bob, "viewer");
  await expect(second.getByText(/You can no longer edit this document/u)).toBeVisible({
    timeout: 45_000,
  });
  await expect(second.getByRole("button", { name: "Add item" })).toBeDisabled();
  await expect(item(second, "Mine")).toBeVisible();
  await changeRole(admin, workspace, bob, "editor");
  await second.close();
});

test("the frame is operable by keyboard alone and has no accessibility violation [FR-COLLAB-006] [NFR-USE-002] [NFR-USE-005]", async () => {
  const id = await createScratch(admin, workspace, "Keyboard plan");
  let seen = { requests: [] as string[], console: [] as string[] };
  const page = await open(adaContext, id, "Keyboard plan", async (opened) => {
    seen = await watch(opened);
  });
  await page.getByRole("heading", { level: 1 }).focus();

  // Tab reaches Rename; Enter opens the field, Enter saves.
  await page.keyboard.press("Tab");
  const reached = page.getByRole("button", { name: "Back to folder" });
  await expect(reached).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Rename" })).toBeFocused();
  await page.keyboard.press("Enter");
  const name = page.getByRole("textbox", { name: "Name" });
  await expect(name).toBeFocused();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.type("Renamed by keyboard");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Renamed by keyboard" })).toBeVisible();

  // The editor's form, from the keyboard.
  const field = page.getByRole("textbox", { name: "New item" });
  await field.focus();
  await page.keyboard.type("By keyboard");
  await page.keyboard.press("Enter");
  await expect(item(page, "By keyboard")).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).focus();
  await page.keyboard.press("Enter");
  await expect(item(page, "By keyboard")).toHaveCount(0);

  // The right panel collapses and expands from the keyboard.
  await page.getByRole("button", { name: "Collapse the right panel" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Expand the right panel" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("tab", { name: "Details" })).toBeVisible();

  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    expect(await violations(page), scheme).toEqual([]);
  }
  expect(seen.requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  expect(await policyViolations(page)).toEqual([]);
  await page.close();
});
