// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// SCR-SHELL-09, the user settings (WP-M1-30) against a stub API.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "./axe.js";
import {
  type Handler,
  json,
  problem,
  profile,
  REFERENCE,
  renderApp,
  SALES,
  serve,
  setUp,
} from "./harness.js";

const NOW = new Date("2026-11-22T12:00:00Z");
const CURRENT = "00000000-0000-4000-8000-0000000005a1";
const LAPTOP = "00000000-0000-4000-8000-0000000005a2";
const TOKEN = "00000000-0000-4000-8000-0000000007a1";
// A stand-in for the value the server returns once; repetitive, so no scanner takes it for a credential.
const SECRET = `dl_pat_${"x".repeat(32)}`;

function session(id: string, change: Record<string, unknown> = {}) {
  return {
    id,
    created_at: "2026-11-20T08:00:00Z",
    last_activity_at: "2026-11-22T11:00:00Z",
    expires_at: "2026-11-23T08:00:00Z",
    address: "192.0.2.10",
    user_agent: "Firefox on Linux",
    two_factor: false,
    current: false,
    ...change,
  };
}

function token(change: Record<string, unknown> = {}) {
  return {
    id: TOKEN,
    name: "nightly export",
    scopes: ["read"],
    workspace_id: null,
    allowed_range: null,
    created_at: "2026-11-01T08:00:00Z",
    expires_at: "2026-12-01T08:00:00Z",
    last_used_at: null,
    ...change,
  };
}

function stubs(change: Record<string, Handler> = {}) {
  let me = profile();
  return serve({
    "GET /api/v1/me": () => json(me),
    "PATCH /api/v1/me": async (request) => {
      const body = (await request.json()) as Record<string, unknown>;
      const { display_name: name, ...preferences } = body;
      me = {
        ...me,
        ...(typeof name === "string" ? { display_name: name } : {}),
        preferences: { ...me.preferences, ...preferences },
      };
      return json(me);
    },
    "GET /api/v1/me/sessions": () =>
      json({
        items: [
          session(CURRENT, { current: true, two_factor: true }),
          session(LAPTOP, { user_agent: "Safari on macOS", address: "198.51.100.7" }),
        ],
      }),
    [`DELETE /api/v1/me/sessions/${LAPTOP}`]: () => new Response(null, { status: 204 }),
    "GET /api/v1/me/tokens": () => json({ items: [] }),
    ...change,
  });
}

function bodyOf(requests: Request[], method: string, path: string) {
  const found = requests.find(
    (request) => request.method === method && new URL(request.url).pathname === path,
  );
  return found === undefined ? undefined : found.json();
}

beforeEach(() => {
  setUp();
  vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("user settings", () => {
  it("has one tab per section, each at its own address, moved through with the arrows [FR-NAV-006]", async () => {
    stubs();
    const { router } = renderApp("/settings/profile");
    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeTruthy();
    const tabs = screen.getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs).toEqual(["Profile", "Preferences", "Sessions", "API tokens", "Security"]);
    screen.getByRole("tab", { name: "Profile" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(router.state.location.pathname).toBe("/settings/preferences");
    expect(screen.getByRole("tab", { name: "Preferences" }).getAttribute("aria-selected")).toBe(
      "true",
    );
    await userEvent.keyboard("{End}");
    expect(router.state.location.pathname).toBe("/settings/security");
    const link = screen.getByRole("link", {
      name: "Change the password or two-factor authentication",
    });
    expect(link.getAttribute("href")).toBe("/auth/realms/datalab/account");
  });

  it("saves the display name, and refuses an empty one [FR-NAV-006]", async () => {
    const stub = stubs();
    renderApp("/settings/profile");
    const name = await screen.findByRole("textbox", { name: "Display name" });
    expect(screen.getByRole<HTMLInputElement>("textbox", { name: "Email" }).readOnly).toBe(true);
    await userEvent.clear(name);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByText("Enter a name.")).toBeTruthy();
    expect(stub.requests.some((request) => request.method === "PATCH")).toBe(false);
    await userEvent.type(name, "Amina Diallo");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Your profile is saved.")).toBeTruthy();
    expect(await bodyOf(stub.requests, "PATCH", "/api/v1/me")).toEqual({
      display_name: "Amina Diallo",
    });
    expect(screen.getByRole("button", { name: "Amina Diallo" })).toBeTruthy();
  });

  it("says why the profile was not saved, with its reference [FR-NAV-006]", async () => {
    stubs({ "PATCH /api/v1/me": () => problem(500, "internal_error") });
    renderApp("/settings/profile");
    const name = await screen.findByRole("textbox", { name: "Display name" });
    await userEvent.type(name, " M.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
  });

  it("changes the theme and the language from the Preferences tab, at once [FR-NAV-006] [FR-NAV-007]", async () => {
    const stub = stubs();
    renderApp("/settings/preferences");
    await userEvent.click(await screen.findByRole("radio", { name: "Dark" }));
    await waitFor(() => {
      expect(document.documentElement.dataset.theme).toBe("dark");
    });
    expect(await bodyOf(stub.requests, "PATCH", "/api/v1/me")).toEqual({ theme: "dark" });
    await userEvent.click(screen.getByRole("combobox", { name: "Language" }));
    await userEvent.click(screen.getByRole("option", { name: "Français" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Paramètres" })).toBeTruthy();
  });
});

describe("sessions", () => {
  it("lists the sessions and revokes another one, never the current [FR-WS-005]", async () => {
    const stub = stubs();
    renderApp("/settings/sessions");
    const table = await screen.findByRole("table", { name: "Where you are signed in" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(rows.at(0)?.textContent).toContain("This session");
    expect(rows.at(0)?.textContent).toContain("Two-factor");
    expect(within(rows.at(0) as HTMLElement).queryByRole("button")).toBeNull();
    expect(rows.at(1)?.textContent).toContain("198.51.100.7");
    await userEvent.click(
      screen.getByRole("button", { name: "Revoke the session on Safari on macOS" }),
    );
    expect(await screen.findByText("The session on Safari on macOS is revoked.")).toBeTruthy();
    expect(
      stub.requests.some(
        (request) =>
          request.method === "DELETE" &&
          new URL(request.url).pathname === `/api/v1/me/sessions/${LAPTOP}`,
      ),
    ).toBe(true);
  });

  it("says why a session was not revoked, with its reference [FR-WS-005]", async () => {
    stubs({ [`DELETE /api/v1/me/sessions/${LAPTOP}`]: () => problem(404, "not_found") });
    renderApp("/settings/sessions");
    await userEvent.click(
      await screen.findByRole("button", { name: "Revoke the session on Safari on macOS" }),
    );
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    expect(screen.queryByText(/is revoked/u)).toBeNull();
  });

  it("shows the loading state, then the error with its reference, and tries again [FR-WS-005]", async () => {
    let answer: () => Response | Promise<Response> = () => new Promise<Response>(() => undefined);
    stubs({ "GET /api/v1/me/sessions": () => answer() });
    const { client } = renderApp("/settings/sessions");
    expect(await screen.findByLabelText("Loading…")).toBeTruthy();
    answer = () => problem(500, "internal_error");
    await client.resetQueries({ queryKey: ["settings", "sessions"] });
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    answer = () => json({ items: [session(CURRENT, { current: true })] });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("This session")).toBeTruthy();
  });
});

describe("API tokens", () => {
  it("says there is no token, creates one, and shows its value once [FR-WS-007]", async () => {
    let tokens: unknown[] = [];
    const stub = stubs({
      "GET /api/v1/me/tokens": () => json({ items: tokens }),
      "POST /api/v1/me/tokens": async (request) => {
        const body = (await request.json()) as Record<string, unknown>;
        tokens = [token({ name: body.name, scopes: body.scopes })];
        return json({ ...token({ name: body.name, scopes: body.scopes }), value: SECRET }, 201);
      },
    });
    renderApp("/settings/tokens");
    expect(await screen.findByText(/You have no API token/u)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Create token" }));
    const dialog = screen.getByRole("dialog", { name: "Create token" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "nightly export");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Write" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));

    const shown = await screen.findByRole("dialog", { name: "Copy your new token" });
    // The value's dialog takes the focus: its first control is the value.
    await waitFor(() => {
      expect(document.activeElement).toBe(within(shown).getByRole("textbox", { name: "Token" }));
    });
    expect(within(shown).getByRole<HTMLInputElement>("textbox", { name: "Token" }).value).toBe(
      SECRET,
    );
    expect(shown.textContent).toContain("This is the only time the token is shown.");
    const body = (await bodyOf(stub.requests, "POST", "/api/v1/me/tokens")) as Record<
      string,
      unknown
    >;
    const { expires_at: expires, ...rest } = body;
    expect(rest).toEqual({
      name: "nightly export",
      scopes: ["read", "write"],
      workspace_id: null,
      allowed_range: null,
    });
    // 30 days from the test's clock, which runs on during the test.
    const days = (new Date(String(expires)).getTime() - NOW.getTime()) / (24 * 3600 * 1000);
    expect(days).toBeCloseTo(30, 3);

    await userEvent.click(within(shown).getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    const table = await screen.findByRole("table", { name: "Your API tokens" });
    expect(table.textContent).toContain("nightly export");
    expect(document.body.innerHTML).not.toContain(SECRET);
    await userEvent.click(screen.getByRole("button", { name: "Create token" }));
    expect(screen.getByRole("dialog", { name: "Create token" })).toBeTruthy();
    expect(document.body.innerHTML).not.toContain(SECRET);
  });

  it("offers the Administer scope to platform administrators only [FR-WS-007]", async () => {
    stubs();
    const first = renderApp("/settings/tokens");
    await userEvent.click(await screen.findByRole("button", { name: "Create token" }));
    let dialog = screen.getByRole("dialog", { name: "Create token" });
    expect(
      within(dialog)
        .getAllByRole("checkbox")
        .map((box) => box.closest("label")?.textContent),
    ).toEqual(["Read", "Write", "Run"]);
    first.unmount();
    stubs({ "GET /api/v1/me": () => json(profile({ is_platform_admin: true })) });
    renderApp("/settings/tokens");
    await userEvent.click(await screen.findByRole("button", { name: "Create token" }));
    dialog = screen.getByRole("dialog", { name: "Create token" });
    expect(within(dialog).getByRole("checkbox", { name: "Administer" })).toBeTruthy();
  });

  it("asks for a name and a scope before creating [FR-WS-007]", async () => {
    const stub = stubs();
    renderApp("/settings/tokens");
    await userEvent.click(await screen.findByRole("button", { name: "Create token" }));
    const dialog = screen.getByRole("dialog", { name: "Create token" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(within(dialog).getByText("Enter a name.")).toBeTruthy();
    expect(within(dialog).queryByText("Choose at least one scope.")).toBeNull();
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "ci");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Read" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(within(dialog).queryByText("Enter a name.")).toBeNull();
    expect(within(dialog).getByText("Choose at least one scope.")).toBeTruthy();
    expect(stub.requests.some((request) => request.method === "POST")).toBe(false);
  });

  it("shows the server's refusal of a token, and asks for a recent sign-in when needed [FR-WS-007]", async () => {
    let answer = () => problem(422, "validation_failed", { title: "The range is not valid." });
    stubs({ "POST /api/v1/me/tokens": () => answer() });
    renderApp("/settings/tokens");
    await userEvent.click(await screen.findByRole("button", { name: "Create token" }));
    const dialog = screen.getByRole("dialog", { name: "Create token" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "ci");
    await userEvent.type(
      within(dialog).getByRole("textbox", { name: "Allowed addresses (optional)" }),
      "nowhere",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await within(dialog).findByText("The range is not valid.")).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: "Copy your new token" })).toBeNull();

    answer = () => problem(403, "reauthentication_required");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await screen.findByRole("dialog", { name: "Confirm it is you" })).toBeTruthy();
  });

  it("revokes a token after confirmation, and nothing on cancel [FR-WS-007]", async () => {
    let tokens = [token()];
    const stub = stubs({
      "GET /api/v1/me/tokens": () => json({ items: tokens }),
      [`DELETE /api/v1/me/tokens/${TOKEN}`]: () => {
        tokens = [];
        return new Response(null, { status: 204 });
      },
    });
    renderApp("/settings/tokens");
    const table = await screen.findByRole("table", { name: "Your API tokens" });
    expect(table.textContent).toContain("Read");
    expect(table.textContent).toContain("All my workspaces");
    expect(table.textContent).toContain("Never");
    await userEvent.click(screen.getByRole("button", { name: "Revoke nightly export" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(stub.requests.some((request) => request.method === "DELETE")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Revoke nightly export" }));
    const confirm = screen.getByRole("dialog", { name: "Revoke nightly export?" });
    await userEvent.click(within(confirm).getByRole("button", { name: "Revoke token" }));
    expect(await screen.findByText("nightly export is revoked.")).toBeTruthy();
    expect(await screen.findByText(/You have no API token/u)).toBeTruthy();
  });

  it("names the workspace a token is limited to [FR-WS-007]", async () => {
    stubs({
      "GET /api/v1/me/tokens": () =>
        json({ items: [token({ workspace_id: SALES, last_used_at: "2026-11-21T08:00:00Z" })] }),
    });
    renderApp("/settings/tokens");
    const table = await screen.findByRole("table", { name: "Your API tokens" });
    expect(table.textContent).toContain("Sales team");
    expect(table.textContent).not.toContain("Never");
  });
});

describe("accessibility", () => {
  it("has no automatic accessibility violation on each tab, in both themes [NFR-USE-002]", async () => {
    stubs({ "GET /api/v1/me/tokens": () => json({ items: [token()] }) });
    for (const section of ["profile", "preferences", "sessions", "tokens", "security"]) {
      const { container, unmount } = renderApp(`/settings/${section}`);
      await screen.findByRole("heading", { level: 1, name: "Settings" });
      if (section === "sessions" || section === "tokens") {
        await screen.findByRole("table");
      }
      delete document.documentElement.dataset.theme;
      expect(await axe(container)).toEqual([]);
      document.documentElement.dataset.theme = "dark";
      expect(await axe(container)).toEqual([]);
      unmount();
    }
  });
});
