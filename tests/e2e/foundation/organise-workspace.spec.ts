// SPDX-License-Identifier: AGPL-3.0-or-later
// Technical story "organise a workspace" (WP-M1-31; #120): create a workspace, create folders,
// move one into the other, delete it, and open the workspace settings, their members and their recycle bin,
// once with the pointer and once by keyboard alone. The steps that need an object (favourite,
// search, delete to the bin and restore) are added by WP-M1-21, with its scratch document.
import { expect, type Locator, type Page, test } from "@playwright/test";

import {
  administrator,
  ORIGIN,
  policyViolations,
  resetPreferences,
  signIn,
  violations,
  watch,
} from "../helpers.js";

/** The workspace's address once created: `/w/{id}`. */
const WORKSPACE = /^https:\/\/localhost\/w\/[0-9a-f-]{36}$/u;

/** Presses `key` until `target` has the focus, at most `limit` times. */
async function reach(page: Page, target: Locator, key: string, limit = 20): Promise<void> {
  for (let pressed = 0; pressed < limit; pressed += 1) {
    if (await target.evaluate((element) => element === document.activeElement)) {
      return;
    }
    await page.keyboard.press(key);
  }
  await expect(target).toBeFocused();
}

async function signedIn(page: Page, keyboard: boolean): Promise<void> {
  await page.goto("/");
  await signIn(page, administrator(), keyboard);
  await resetPreferences(page);
  await page.reload();
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor();
}

test("organise a workspace with the pointer [FR-NAV-002] [FR-NAV-004] [FR-NAV-005] [FR-VER-004]", async ({
  page,
}) => {
  const seen = await watch(page);
  await signedIn(page, false);

  // A new workspace: its creator lands in it, as its administrator.
  await page.getByRole("button", { name: "New workspace" }).click();
  const create = page.getByRole("dialog", { name: "New workspace" });
  await create.getByRole("textbox", { name: "Name" }).fill("Organised by pointer");
  await create.getByRole("textbox", { name: "Description" }).fill("End-to-end story");
  await create.getByRole("button", { name: "Create" }).click();
  await expect(page).toHaveURL(WORKSPACE);
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1, name: "Organised by pointer" })).toBeVisible();
  await expect(main.getByText("This folder is empty. Create something here.")).toBeVisible();

  // Two folders at the root.
  for (const name of ["Reports", "Archive"]) {
    await main.getByRole("button", { name: "New", exact: true }).click();
    await page.getByRole("menuitem", { name: "Folder" }).click();
    const dialog = page.getByRole("dialog", { name: "New folder" });
    await dialog.getByRole("textbox", { name: "Name" }).fill(name);
    await dialog.getByRole("button", { name: "Create" }).click();
    await expect(main.getByRole("link", { name })).toBeVisible();
  }

  // Reports into Archive.
  await main.getByRole("button", { name: "Actions for Reports" }).click();
  await page.getByRole("menuitem", { name: "Move" }).click();
  const move = page.getByRole("dialog", { name: "Move 1 item" });
  await move.getByRole("treeitem", { name: "Archive" }).click();
  await move.getByRole("button", { name: "Move here" }).click();
  await expect(page.getByText("Moved.")).toBeVisible();
  await expect(main.getByRole("link", { name: "Reports" })).toHaveCount(0);

  // The folder's own address, then Reports deleted for good from it.
  await main.getByRole("link", { name: "Archive" }).click();
  await expect(page).toHaveURL(/\/w\/[0-9a-f-]{36}\/f\/[0-9a-f-]{36}$/u);
  await expect(main.getByRole("heading", { level: 1, name: "Archive" })).toBeVisible();
  const folder = page.url();
  await page.reload();
  await expect(main.getByRole("link", { name: "Reports" })).toBeVisible();
  expect(page.url()).toBe(folder);
  await main.getByRole("button", { name: "Actions for Reports" }).click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  await page
    .getByRole("dialog", { name: "Delete this folder?" })
    .getByRole("button", { name: "Delete folder" })
    .click();
  await expect(page.getByText("Deleted.")).toBeVisible();
  await expect(main.getByText("This folder is empty. Create something here.")).toBeVisible();

  // The workspace settings, from ⚙: the members, the creator its only administrator; then the
  // recycle bin, empty, since folders never go there.
  await main.getByRole("button", { name: "Workspace settings" }).click();
  await expect(page).toHaveURL(/\/w\/[0-9a-f-]{36}\/settings\/members$/u);
  await expect(
    main.getByRole("heading", { level: 1, name: "Organised by pointer · Settings" }),
  ).toBeVisible();
  const members = main.getByRole("table", { name: "Members of the workspace" });
  await expect(members.getByRole("cell", { name: "Administrator" })).toBeVisible();
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    expect(await violations(page), scheme).toEqual([]);
  }
  await main.getByRole("tab", { name: "Recycle bin" }).click();
  await expect(page).toHaveURL(/\/w\/[0-9a-f-]{36}\/settings\/bin$/u);
  await expect(main.getByText("The recycle bin is empty.")).toBeVisible();
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    expect(await violations(page), scheme).toEqual([]);
  }

  expect(seen.requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  expect(await policyViolations(page)).toEqual([]);
});

test("organise a workspace by keyboard alone [FR-NAV-002] [FR-NAV-005] [FR-VER-004] [FR-NAV-008]", async ({
  page,
}) => {
  await signedIn(page, true);
  const main = page.getByRole("main");

  // Enter in the name field creates: the dialog's Create is the form's submit button.
  await page.getByRole("button", { name: "New workspace" }).focus();
  await page.keyboard.press("Enter");
  const create = page.getByRole("dialog", { name: "New workspace" });
  await expect(create.getByRole("textbox", { name: "Name" })).toBeFocused();
  await page.keyboard.type("Organised by keyboard");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(WORKSPACE);
  await expect(
    main.getByRole("heading", { level: 1, name: "Organised by keyboard" }),
  ).toBeVisible();
  // The content region took the focus on arrival (FR-NAV-008): its heading, or the region itself
  // while the folder was still loading.
  expect(await main.evaluate((region) => region.contains(document.activeElement))).toBe(true);

  for (const name of ["Reports", "Archive"]) {
    await main.getByRole("button", { name: "New", exact: true }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("menuitem", { name: "Folder" })).toBeFocused();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "New folder" });
    await expect(dialog.getByRole("textbox", { name: "Name" })).toBeFocused();
    await page.keyboard.type(name);
    await page.keyboard.press("Enter");
    await expect(main.getByRole("link", { name })).toBeVisible();
  }

  // The row's menu, the destination tree with the arrows, then "Move here".
  await main.getByRole("button", { name: "Actions for Reports" }).focus();
  await page.keyboard.press("Enter");
  await reach(page, page.getByRole("menuitem", { name: "Move" }), "ArrowDown");
  await page.keyboard.press("Enter");
  const move = page.getByRole("dialog", { name: "Move 1 item" });
  const archive = move.getByRole("treeitem", { name: "Archive" });
  await archive.waitFor();
  await reach(page, move.getByRole("treeitem").first(), "Tab");
  await reach(page, archive, "ArrowDown");
  await page.keyboard.press("Enter");
  await reach(page, move.getByRole("button", { name: "Move here" }), "Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Moved.")).toBeVisible();

  // ⚙ opens the settings on their members; focus goes to their heading. The arrow key moves to
  // the recycle bin tab.
  await main.getByRole("button", { name: "Workspace settings" }).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/settings\/members$/u);
  await expect(main.getByRole("heading", { level: 1 })).toBeFocused();
  await reach(page, main.getByRole("tab", { name: "Members" }), "Tab");
  await page.keyboard.press("ArrowRight");
  await expect(page).toHaveURL(/\/settings\/bin$/u);
  await expect(main.getByText("The recycle bin is empty.")).toBeVisible();
  await expect(main.getByRole("tab", { name: "Recycle bin" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});
