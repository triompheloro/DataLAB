// SPDX-License-Identifier: AGPL-3.0-or-later
// Technical story "history and publication" (WP-M1-42; US-009, its M1 part), on a document of the
// test-only `scratch` kind in the editor frame. An editor and a viewer, each in a browser of their
// own:
// - the editor publishes, and the viewer sees the published content only;
// - the history lists the versions with their authors; a version opens read-only and is compared
//   with the current document;
// - the editor restores a version, and discards changes after a confirmation;
// - everything is operable by keyboard and passes the accessibility rules in both themes.
import { randomBytes } from "node:crypto";

import { type BrowserContext, expect, type Page, test } from "@playwright/test";

import {
  api,
  createScratch,
  firstSignIn,
  invite,
  newContext,
  type Person,
} from "../collaboration.js";
import { administrator, ORIGIN, resetPreferences, signIn, violations, watch } from "../helpers.js";

const RUN = randomBytes(3).toString("hex");
const ADA = "Ada Admin";
const CAROL = `Carol ${RUN}`;

test.describe.configure({ mode: "serial" });

let workspace = "";
let adaContext: BrowserContext;
let carolContext: BrowserContext;
let admin: Page;
let carol: Person;

test.beforeAll(async ({ browser }) => {
  adaContext = await newContext(browser);
  admin = await adaContext.newPage();
  await admin.goto("/");
  await signIn(admin, administrator());
  await resetPreferences(admin);
  await admin.reload();
  await admin.getByRole("navigation", { name: "Main navigation" }).waitFor();
  const made = await api(admin, "POST", "/api/v1/workspaces", { name: `History ${RUN}` });
  expect(made.status).toBe(201);
  const me = await api(admin, "GET", "/api/v1/me");
  const found = (me.body["workspaces"] as { id: string; name: string }[]).find(
    (each) => each.name === `History ${RUN}`,
  );
  expect(found).toBeDefined();
  workspace = found?.id ?? "";
  carol = await invite(admin, workspace, CAROL, "viewer");
  carolContext = (await firstSignIn(browser, carol, `/w/${workspace}`)).context;
});

test.afterAll(async () => {
  await adaContext.close();
  await carolContext.close();
});

async function open(context: BrowserContext, id: string, name: string): Promise<Page> {
  const page = await context.newPage();
  await page.goto(`/w/${workspace}/sheets/${id}`);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
  return page;
}

async function add(page: Page, text: string): Promise<void> {
  const field = page.getByRole("textbox", { name: "New item" });
  await field.fill(text);
  await field.press("Enter");
  await expect(page.getByRole("textbox", { name: `Text of ${text}` })).toBeVisible();
}

const item = (page: Page, text: string) => page.getByRole("textbox", { name: `Text of ${text}` });
const bar = (page: Page) => page.getByRole("group", { name: "Document" });
const saved = (page: Page) => expect(bar(page).getByRole("status")).toHaveText("Saved");

test("publishing shows viewers the published content only [FR-VER-003] [FR-COLLAB-010]", async () => {
  const id = await createScratch(admin, workspace, "Plan to publish");
  const seen = { requests: [] as string[], console: [] as string[] };
  const page = await adaContext.newPage();
  Object.assign(seen, await watch(page));
  await page.goto(`/w/${workspace}/sheets/${id}`);
  await expect(page.getByRole("heading", { level: 1, name: "Plan to publish" })).toBeVisible();
  await expect(bar(page).getByText("Draft")).toBeVisible();

  // Before the first publication a viewer is told there is nothing to read yet.
  const early = await open(carolContext, id, "Plan to publish");
  await expect(early.getByText("This document is not published yet.")).toBeVisible();
  await early.close();

  await add(page, "First item");
  await saved(page);
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText(/Viewers now see this version/u)).toBeVisible();
  await expect(bar(page).getByText("Published")).toBeVisible();

  const viewer = await open(carolContext, id, "Plan to publish");
  await expect(viewer.getByText("First item", { exact: true })).toBeVisible();
  // A viewer has neither the history nor the publication controls.
  await expect(viewer.getByRole("button", { name: "History" })).toHaveCount(0);
  await expect(viewer.getByRole("button", { name: "Publish" })).toHaveCount(0);

  await add(page, "Second item");
  await saved(page);
  // The state is read again two seconds after the last change.
  await expect(bar(page).getByText("Unpublished changes")).toBeVisible({ timeout: 5000 });
  // The viewer polls the published content every 5 seconds: after one poll that began once the
  // draft was saved, it still shows the published content only.
  await viewer.waitForResponse(
    (answer) => answer.url().includes(`/documents/${id}/content`) && answer.status() === 200,
    { timeout: 15_000 },
  );
  await expect(viewer.getByText("First item", { exact: true })).toBeVisible();
  await expect(viewer.getByText("Second item", { exact: true })).toHaveCount(0);

  expect(seen.requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  await page.close();
  await viewer.close();
});

test("the history lists, opens, compares and restores; discarding asks first [FR-VER-001] [FR-VER-002] [FR-VER-003]", async () => {
  const id = await createScratch(admin, workspace, "Plan with history");
  const page = await open(adaContext, id, "Plan with history");
  await add(page, "Alpha");
  await saved(page);
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(bar(page).getByText("Published")).toBeVisible();
  await add(page, "Beta");
  await saved(page);
  const named = await api(admin, "POST", `/api/v1/documents/${id}/versions`, {
    name: "Alpha and beta",
  });
  expect(named.status).toBe(201);

  // The history: the versions with their author, the name and the Published chip.
  await page.getByRole("button", { name: "History" }).click();
  const panel = page.getByRole("tabpanel");
  const published = panel.getByRole("button", { name: /Published/u });
  const betaVersion = panel.getByRole("button", { name: /Alpha and beta/u });
  await expect(published).toBeVisible();
  await expect(betaVersion).toContainText(ADA);

  // A version opens read-only, with its banner, from the keyboard.
  await published.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(/Viewing version of/u)).toBeVisible();
  await expect(page.getByText("Alpha", { exact: true })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "New item" })).toHaveCount(0);

  // Compared with the current document, the item added since is listed.
  await page.getByRole("button", { name: "Compare with current" }).click();
  await expect(panel.getByText("Only in the current document")).toBeVisible();
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    expect(await violations(page), scheme).toEqual([]);
  }

  // Restore: the draft takes the published content again.
  await page.getByRole("button", { name: "Restore this version" }).click();
  await expect(page.getByText(/Version restored/u)).toBeVisible();
  await expect(item(page, "Alpha")).toBeVisible();
  await expect(item(page, "Beta")).toHaveCount(0);
  await expect(bar(page).getByText("Published")).toBeVisible({ timeout: 5000 });

  // Discard asks first, then returns the draft to the published version.
  await add(page, "Gamma");
  await saved(page);
  await expect(bar(page).getByText("Unpublished changes")).toBeVisible({ timeout: 5000 });
  await bar(page).getByRole("button", { name: "Discard changes" }).click();
  const dialog = page.getByRole("dialog", { name: "Discard the changes?" });
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(item(page, "Gamma")).toBeVisible();
  await bar(page).getByRole("button", { name: "Discard changes" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Discard changes" }).click();
  await expect(page.getByText(/Changes discarded/u)).toBeVisible();
  await expect(item(page, "Gamma")).toHaveCount(0);
  await expect(item(page, "Alpha")).toBeVisible();
  await page.close();
});
