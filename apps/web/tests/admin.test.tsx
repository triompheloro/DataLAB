// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// SCR-ADM-05, the platform administration and its Users section (WP-M1-33) against a stub API.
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
  serve,
  setUp,
} from "./harness.js";

const NOW = new Date("2026-11-22T12:00:00Z");
const ADMIN = profile({ is_platform_admin: true, may_create_workspaces: true });
const AMINA = "00000000-0000-4000-8000-0000000000aa";
const BRUNO = "00000000-0000-4000-8000-0000000000b1";
const CLARA = "00000000-0000-4000-8000-0000000000c1";
// A stand-in for the value the server returns once; repetitive, so no scanner takes it for a credential.
const PASSWORD = "x".repeat(16);

function person(id: string, name: string, change: Record<string, unknown> = {}) {
  return {
    id,
    email: `${name.toLowerCase()}@example.test`,
    display_name: name,
    status: "active",
    is_platform_admin: false,
    administration: {
      origin: "federated",
      groups: [],
      last_sign_in_at: "2026-11-21T09:30:00Z",
    },
    ...change,
  };
}

function people() {
  return [
    person(AMINA, "Amina", { is_platform_admin: true }),
    person(BRUNO, "Bruno", {
      administration: {
        origin: "local",
        groups: [
          { id: "00000000-0000-4000-8000-0000000000f1", name: "Analysts", origin: "local" },
          { id: "00000000-0000-4000-8000-0000000000f2", name: "Sales", origin: "federated" },
        ],
        last_sign_in_at: null,
      },
    }),
    person(CLARA, "Clara", { status: "deactivated" }),
  ];
}

function stubs(change: Record<string, Handler> = {}, me = ADMIN) {
  let users = people();
  const setStatus = (id: string, status: string) => {
    users = users.map((user) => (user.id === id ? { ...user, status } : user));
    return json(users.find((user) => user.id === id));
  };
  return serve({
    "GET /api/v1/me": () => json(me),
    "GET /api/v1/users": () => json({ items: users, next_cursor: null }),
    [`POST /api/v1/users/${BRUNO}/deactivate`]: () => setStatus(BRUNO, "deactivated"),
    [`POST /api/v1/users/${CLARA}/reactivate`]: () => setStatus(CLARA, "active"),
    "POST /api/v1/users/invitations": async (request) => {
      const body = (await request.json()) as { email: string; display_name: string };
      const user = person("00000000-0000-4000-8000-0000000000d1", body.display_name, {
        email: body.email,
        administration: { origin: "local", groups: [], last_sign_in_at: null },
      });
      users = [...users, user];
      return json({ user, temporary_password: PASSWORD }, 201);
    },
    [`POST /api/v1/users/${CLARA}/reassign`]: () => json({ count: 3 }),
    ...change,
  });
}

function posted(requests: Request[], path: string) {
  return requests.filter(
    (request) => request.method === "POST" && new URL(request.url).pathname === path,
  );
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

describe("the administration area", () => {
  it("is neither offered nor reachable to anyone but a platform administrator [FR-WS-020]", async () => {
    const stub = stubs({}, profile());
    renderApp("/admin/users");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeTruthy();
    const navigation = screen.getByRole("navigation", { name: "Main navigation" });
    expect(within(navigation).queryByRole("link", { name: "Platform administration" })).toBeNull();
    expect(stub.requests.some((request) => new URL(request.url).pathname === "/api/v1/users")).toBe(
      false,
    );
  });

  it("has only the sections built so far; the others' addresses are not found [FR-WS-020]", async () => {
    stubs();
    const { router } = renderApp("/");
    const navigation = await screen.findByRole("navigation", { name: "Main navigation" });
    await userEvent.click(
      within(navigation).getByRole("link", { name: "Platform administration" }),
    );
    expect(router.state.location.pathname).toBe("/admin/users");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Platform administration" }),
    ).toBeTruthy();
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
      "Users",
      "Groups",
      "Workspaces",
    ]);
    await waitFor(() => {
      expect(document.title).toBe("Users · Platform administration · DataLab");
    });
    await router.navigate("/admin/auth");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeTruthy();
  });
});

describe("users", () => {
  it("lists every user with origin, groups, last sign-in and status, and filters them [FR-WS-020]", async () => {
    stubs();
    renderApp("/admin/users");
    const table = await screen.findByRole("table", { name: "Users of the platform" });
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((cell) => cell.textContent);
    expect(headers).toEqual([
      "Name",
      "Email",
      "Origin",
      "Groups",
      "Last sign-in",
      "Status",
      "Actions",
    ]);
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((row) => within(row).getAllByRole("cell")[0]?.textContent)).toEqual([
      "Amina",
      "Bruno",
      "Clara",
    ]);
    const cells = (row: number) =>
      within(rows.at(row) as HTMLElement)
        .getAllByRole("cell")
        .map((cell) => cell.textContent);
    expect(cells(0).slice(1, 6)).toEqual([
      "amina@example.test",
      "Identity provider",
      "None",
      "21 Nov 2026, 10:30",
      "Active",
    ]);
    expect(cells(1).slice(2, 5)).toEqual(["Local", "Analysts, Sales", "Never"]);
    expect(cells(2)[5]).toBe("Deactivated");
    expect(
      within(rows[2] as HTMLElement).getByRole("button", { name: "Reactivate Clara" }),
    ).toBeTruthy();

    await userEvent.type(screen.getByRole("searchbox", { name: "Filter by name or email" }), "BRU");
    expect(within(table).getAllByRole("row")).toHaveLength(2);
    await userEvent.clear(screen.getByRole("searchbox", { name: "Filter by name or email" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Filter by name or email" }), "zz");
    expect(screen.getByText("No user matches the filter.")).toBeTruthy();
  });

  it("shows the error with its reference, and tries again [FR-WS-020]", async () => {
    let answer: () => Response = () => problem(500, "internal_error");
    stubs({ "GET /api/v1/users": () => answer() });
    renderApp("/admin/users");
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    answer = () => json({ items: people(), next_cursor: null });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("table", { name: "Users of the platform" })).toBeTruthy();
  });

  it("invites a user and shows the temporary password once [FR-WS-020]", async () => {
    const stub = stubs();
    renderApp("/admin/users");
    await userEvent.click(await screen.findByRole("button", { name: "Invite a user" }));
    const dialog = screen.getByRole("dialog", { name: "Invite a user" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Invite" }));
    expect(within(dialog).getByText("Enter an email address.")).toBeTruthy();
    expect(within(dialog).getByText("Enter a name.")).toBeTruthy();
    expect(posted(stub.requests, "/api/v1/users/invitations")).toHaveLength(0);
    await userEvent.type(
      within(dialog).getByRole("textbox", { name: "Email" }),
      "dina@example.test",
    );
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "Dina");
    await userEvent.click(within(dialog).getByRole("button", { name: "Invite" }));
    const shown = await screen.findByRole("dialog", { name: "Dina is invited" });
    expect(
      within(shown).getByRole<HTMLInputElement>("textbox", { name: "Temporary password" }).value,
    ).toBe(PASSWORD);
    const [request] = posted(stub.requests, "/api/v1/users/invitations");
    expect(await request?.json()).toEqual({ email: "dina@example.test", display_name: "Dina" });
    await userEvent.click(within(shown).getByRole("button", { name: "Done" }));
    expect(screen.queryByText(PASSWORD)).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("Dina is invited.");
    expect(await screen.findByRole("cell", { name: "Dina" })).toBeTruthy();
  });

  it("says why a user was not invited, with its reference [FR-WS-020]", async () => {
    stubs({ "POST /api/v1/users/invitations": () => problem(409, "conflict") });
    renderApp("/admin/users");
    await userEvent.click(await screen.findByRole("button", { name: "Invite a user" }));
    const dialog = screen.getByRole("dialog", { name: "Invite a user" });
    await userEvent.type(
      within(dialog).getByRole("textbox", { name: "Email" }),
      "bruno@example.test",
    );
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "Bruno");
    await userEvent.click(within(dialog).getByRole("button", { name: "Invite" }));
    expect(await within(dialog).findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    expect(within(dialog).getByText("The user was not invited.")).toBeTruthy();
  });

  it("states what deactivation ends before it deactivates [FR-WS-021]", async () => {
    const stub = stubs();
    renderApp("/admin/users");
    await userEvent.click(await screen.findByRole("button", { name: "Deactivate Bruno" }));
    const dialog = screen.getByRole("dialog", { name: "Deactivate Bruno?" });
    expect(within(dialog).getByText(/sessions and API tokens end at once/u)).toBeTruthy();
    expect(within(dialog).getByText(/scheduled jobs are suspended/u)).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(posted(stub.requests, `/api/v1/users/${BRUNO}/deactivate`)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Deactivate Bruno" }));
    await userEvent.click(
      within(screen.getByRole("dialog", { name: "Deactivate Bruno?" })).getByRole("button", {
        name: "Deactivate",
      }),
    );
    expect(await screen.findByText("Bruno is deactivated.")).toBeTruthy();
    expect(posted(stub.requests, `/api/v1/users/${BRUNO}/deactivate`)).toHaveLength(1);
    expect(await screen.findByRole("button", { name: "Reactivate Bruno" })).toBeTruthy();
  });

  it("keeps the dialog open with the reason when deactivation is refused [FR-WS-021]", async () => {
    stubs({ [`POST /api/v1/users/${BRUNO}/deactivate`]: () => problem(409, "conflict") });
    renderApp("/admin/users");
    await userEvent.click(await screen.findByRole("button", { name: "Deactivate Bruno" }));
    const dialog = screen.getByRole("dialog", { name: "Deactivate Bruno?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    expect(await within(dialog).findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText(`Reference: ${REFERENCE}`)).toBeNull();
  });

  it("reactivates a user [FR-WS-021]", async () => {
    const stub = stubs();
    renderApp("/admin/users");
    await userEvent.click(await screen.findByRole("button", { name: "Reactivate Clara" }));
    expect(await screen.findByText("Clara is active again.")).toBeTruthy();
    expect(posted(stub.requests, `/api/v1/users/${CLARA}/reactivate`)).toHaveLength(1);
    expect(await screen.findByRole("button", { name: "Deactivate Clara" })).toBeTruthy();
  });

  it("reassigns a user's documents to another active user [FR-WS-021]", async () => {
    const stub = stubs();
    renderApp("/admin/users");
    await userEvent.click(
      await screen.findByRole("button", { name: "Reassign documents of Clara" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Reassign the documents of Clara" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Reassign" }));
    expect(within(dialog).getByText("Choose the new owner.")).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("combobox", { name: "New owner" }));
    const options = screen.getAllByRole("option").map((option) => option.textContent);
    // Active users other than Clara herself.
    expect(options).toEqual(["Amina (amina@example.test)", "Bruno (bruno@example.test)"]);
    await userEvent.click(screen.getByRole("option", { name: "Bruno (bruno@example.test)" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Reassign" }));
    expect(await screen.findByText("3 objects of Clara now belong to Bruno.")).toBeTruthy();
    const [request] = posted(stub.requests, `/api/v1/users/${CLARA}/reassign`);
    expect(await request?.json()).toEqual({ owner_id: BRUNO });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says why the documents were not reassigned [FR-WS-021]", async () => {
    stubs({ [`POST /api/v1/users/${CLARA}/reassign`]: () => problem(409, "conflict") });
    renderApp("/admin/users");
    await userEvent.click(
      await screen.findByRole("button", { name: "Reassign documents of Clara" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Reassign the documents of Clara" });
    await userEvent.click(within(dialog).getByRole("combobox", { name: "New owner" }));
    await userEvent.click(screen.getByRole("option", { name: "Amina (amina@example.test)" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Reassign" }));
    expect(await within(dialog).findByText("The documents were not reassigned.")).toBeTruthy();
    expect(within(dialog).getByText(`Reference: ${REFERENCE}`)).toBeTruthy();
  });

  it("works by keyboard alone [FR-WS-021] [NFR-USE-002]", async () => {
    const stub = stubs();
    renderApp("/admin/users");
    const button = await screen.findByRole("button", { name: "Deactivate Bruno" });
    button.focus();
    await userEvent.keyboard("{Enter}");
    const dialog = screen.getByRole("dialog", { name: "Deactivate Bruno?" });
    await waitFor(() => {
      expect(dialog.contains(document.activeElement)).toBe(true);
    });
    await userEvent.keyboard("{Escape}");
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "Deactivate Bruno" }));
    });
    await userEvent.tab({ shift: true });
    await userEvent.tab();
    expect(document.activeElement?.textContent).toBe("Deactivate");
    expect(posted(stub.requests, `/api/v1/users/${BRUNO}/deactivate`)).toHaveLength(0);
  });

  it("is translated into French [FR-WS-020]", async () => {
    stubs({}, { ...ADMIN, preferences: { language: "fr" } });
    renderApp("/admin/users");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Administration de la plateforme" }),
    ).toBeTruthy();
    const table = await screen.findByRole("table", { name: "Utilisateurs de la plateforme" });
    expect(within(table).getAllByRole("cell", { name: "Fournisseur d’identité" })).toHaveLength(2);
    expect(within(table).getByRole("cell", { name: "Jamais" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Réactiver Clara" })).toBeTruthy();
  });
});

describe("accessibility", () => {
  it("has no automatic accessibility violation, in both themes [NFR-USE-002] [FR-WS-020]", async () => {
    stubs();
    renderApp("/admin/users");
    await screen.findByRole("table", { name: "Users of the platform" });
    const check = async () => {
      delete document.documentElement.dataset.theme;
      expect(await axe(document.body)).toEqual([]);
      document.documentElement.dataset.theme = "dark";
      expect(await axe(document.body)).toEqual([]);
    };
    await check();
    await userEvent.click(screen.getByRole("button", { name: "Invite a user" }));
    await check();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Deactivate Bruno" }));
    await check();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Reassign documents of Clara" }));
    await check();
  });
});

describe("a failed refresh", () => {
  it("keeps the temporary password on screen and says the list failed inline [FR-WS-020]", async () => {
    let fails = false;
    stubs({
      "GET /api/v1/users": () =>
        fails ? problem(500, "internal_error") : json({ items: people(), next_cursor: null }),
      "POST /api/v1/users/invitations": () => {
        fails = true;
        return json(
          {
            user: person("00000000-0000-4000-8000-0000000000d1", "Dina"),
            temporary_password: PASSWORD,
          },
          201,
        );
      },
    });
    renderApp("/admin/users");
    await userEvent.click(await screen.findByRole("button", { name: "Invite a user" }));
    const dialog = screen.getByRole("dialog", { name: "Invite a user" });
    await userEvent.type(
      within(dialog).getByRole("textbox", { name: "Email" }),
      "dina@example.test",
    );
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "Dina");
    await userEvent.click(within(dialog).getByRole("button", { name: "Invite" }));
    const shown = await screen.findByRole("dialog", { name: "Dina is invited" });
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    expect(
      within(shown).getByRole<HTMLInputElement>("textbox", { name: "Temporary password" }).value,
    ).toBe(PASSWORD);
    expect(screen.getByRole("table", { name: "Users of the platform" })).toBeTruthy();
  });
});
