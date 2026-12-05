// SPDX-License-Identifier: AGPL-3.0-or-later
// What the stories of shared editing share (WP-M1-39): calls to the API as the page makes them,
// a second person, a document of the test-only `scratch` kind, and a network that can be cut.
import { randomBytes } from "node:crypto";

import { type Browser, type BrowserContext, expect, type Page } from "@playwright/test";

import { ORIGIN } from "./helpers.js";

export interface Answer {
  status: number;
  body: Record<string, unknown>;
}

/** A call to the API with the page's session and its anti-forgery token. */
export async function api(
  page: Page,
  method: string,
  path: string,
  body?: Record<string, unknown>,
): Promise<Answer> {
  return page.evaluate(
    async ({ method: verb, path: address, body: payload }) => {
      const token = /(?:^|; )__Host-dl_csrf=([^;]*)/u.exec(document.cookie)?.[1] ?? "";
      const answer = await fetch(address, {
        method: verb,
        headers: { "Content-Type": "application/json", "X-DL-CSRF": decodeURIComponent(token) },
        body: payload === undefined ? undefined : JSON.stringify(payload),
      });
      const text = await answer.text();
      return {
        status: answer.status,
        body: text === "" ? {} : (JSON.parse(text) as Record<string, unknown>),
      };
    },
    { method, path, body },
  );
}

/** A document of the test-only `scratch` kind, at the root of a workspace; returns its id. */
export async function createScratch(page: Page, workspace: string, name: string): Promise<string> {
  const made = await api(page, "POST", "/api/v1/documents", {
    kind: "scratch",
    name,
    workspace_id: workspace,
  });
  expect(made.status).toBe(201);
  return made.body["id"] as string;
}

export interface Person {
  name: string;
  email: string;
  id: string;
  temporaryPassword: string;
}

/** Invites a person, as the administrator on `page`, and adds them to `workspace` with `role`. */
export async function invite(
  page: Page,
  workspace: string,
  name: string,
  role: "editor" | "viewer",
): Promise<Person> {
  const email = `${name.toLowerCase().replaceAll(" ", "-")}@example.org`;
  const invited = await api(page, "POST", "/api/v1/users/invitations", {
    display_name: name,
    email,
  });
  expect(invited.status).toBe(201);
  const user = invited.body["user"] as { id: string };
  const added = await api(page, "PUT", `/api/v1/workspaces/${workspace}/members/${user.id}`, {
    principal_type: "user",
    role,
  });
  expect(added.status).toBeLessThan(300);
  return {
    name,
    email,
    id: user.id,
    temporaryPassword: invited.body["temporary_password"] as string,
  };
}

/** Changes `person`'s role in `workspace`, as the administrator on `page`. */
export async function changeRole(
  page: Page,
  workspace: string,
  person: Person,
  role: "editor" | "viewer",
): Promise<void> {
  const changed = await api(page, "PUT", `/api/v1/workspaces/${workspace}/members/${person.id}`, {
    principal_type: "user",
    role,
  });
  expect(changed.status).toBeLessThan(300);
}

/** Whether the engine lets a test read the clipboard (Chromium only). */
export function canReadClipboard(browser: Browser | null | undefined): boolean {
  return browser?.browserType().name() === "chromium";
}

/** A browser of its own: the settings of the suite's own pages, and the clipboard. */
export function newContext(browser: Browser): Promise<BrowserContext> {
  return browser.newContext({
    baseURL: ORIGIN,
    ignoreHTTPSErrors: true,
    locale: "en-GB",
    timezoneId: "UTC",
    reducedMotion: "reduce",
    viewport: { width: 1280, height: 720 },
    // Only Chromium has these permissions; the other engines refuse to know them.
    permissions: canReadClipboard(browser) ? ["clipboard-read", "clipboard-write"] : [],
  });
}

/** A browser of its own for `person`, signed in for the first time: the temporary password is
 * replaced at the identity server. */
export async function firstSignIn(
  browser: Browser,
  person: Person,
  address: string,
): Promise<{ context: BrowserContext; page: Page }> {
  const context = await newContext(browser);
  const page = await context.newPage();
  await page.goto(address);
  await page.locator("#username").fill(person.email);
  await page.locator("#password").fill(person.temporaryPassword);
  await page.locator("#kc-login").click();
  const chosen = `Long and unusual ${randomBytes(12).toString("base64url")}`;
  await page.locator("#password-new").fill(chosen);
  await page.locator("#password-confirm").fill(chosen);
  await page.locator("#password-confirm").press("Enter");
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor({ timeout: 30_000 });
  return { context, page };
}

export interface Network {
  /** The connection to the sync service ends and no other can be made. */
  cut: () => Promise<void>;
  restore: () => Promise<void>;
}

/** A page whose network can be cut: the browser is put offline, and the sockets already open,
 * which going offline does not end, are closed. Call it before the page opens the document. */
export async function cuttable(page: Page): Promise<Network> {
  const open = new Set<{ close: () => Promise<void> }>();
  let down = false;
  await page.routeWebSocket(/\/sync\/v1\//u, (socket) => {
    if (down) {
      void socket.close();
      return;
    }
    socket.connectToServer();
    open.add({ close: () => socket.close() });
  });
  return {
    cut: async () => {
      down = true;
      await page.context().setOffline(true);
      for (const socket of open) await socket.close();
      open.clear();
    },
    restore: async () => {
      down = false;
      await page.context().setOffline(false);
    },
  };
}

/** Waits until the browser's copy of the document holds something: the changes are kept even if
 * the page is closed now. */
export async function copyKept(page: Page): Promise<void> {
  await expect
    .poll(() =>
      page.evaluate(
        () =>
          new Promise<number>((resolve, reject) => {
            const opening = indexedDB.open("datalab-documents", 1);
            opening.onerror = () => {
              reject(new Error("no database"));
            };
            opening.onsuccess = () => {
              const counting = opening.result
                .transaction("states", "readonly")
                .objectStore("states")
                .count();
              counting.onsuccess = () => {
                resolve(counting.result);
              };
            };
          }),
      ),
    )
    .toBeGreaterThan(0);
}
