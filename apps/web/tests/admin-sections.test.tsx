// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// SCR-ADM-05, the Groups and Workspaces sections of the platform administration (WP-M1-36)
// against a stub API.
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

const ADMIN = profile({ is_platform_admin: true, may_create_workspaces: true });
const ANALYSTS = "00000000-0000-4000-8000-0000000000f1";
const SSO = "00000000-0000-4000-8000-0000000000f2";
const BRUNO = "00000000-0000-4000-8000-0000000000b1";
const CLARA = "00000000-0000-4000-8000-0000000000c1";
const ETAG = 'W/"3"';

function person(id: string, name: string) {
  return {
    id,
    email: `${name.toLowerCase()}@example.test`,
    display_name: name,
    status: "active",
    is_platform_admin: false,
    administration: { origin: "local", groups: [], last_sign_in_at: null },
  };
}

function stubs(change: Record<string, Handler> = {}) {
  let groups = [
    { id: SSO, name: "Sales (SSO)", origin: "federated" },
    { id: ANALYSTS, name: "Analysts", origin: "local" },
  ];
  let analysts = [person(BRUNO, "Bruno")];
  let creation = "platform_admins";
  return serve({
    "GET /api/v1/me": () => json(ADMIN),
    "GET /api/v1/users": () =>
      json({ items: [person(BRUNO, "Bruno"), person(CLARA, "Clara")], next_cursor: null }),
    "GET /api/v1/groups": () => json({ items: groups, next_cursor: null }),
    "POST /api/v1/groups": async (request) => {
      const { name } = (await request.json()) as { name: string };
      const created = { id: "00000000-0000-4000-8000-0000000000f3", name, origin: "local" };
      groups = [...groups, created];
      return json(created, 201);
    },
    [`PATCH /api/v1/groups/${ANALYSTS}`]: async (request) => {
      const { name } = (await request.json()) as { name: string };
      groups = groups.map((group) => (group.id === ANALYSTS ? { ...group, name } : group));
      return json(groups.find((group) => group.id === ANALYSTS));
    },
    [`DELETE /api/v1/groups/${ANALYSTS}`]: () => {
      groups = groups.filter((group) => group.id !== ANALYSTS);
      return new Response(null, { status: 204 });
    },
    [`GET /api/v1/groups/${ANALYSTS}/members`]: () => json({ items: analysts, next_cursor: null }),
    [`GET /api/v1/groups/${SSO}/members`]: () =>
      json({ items: [person(CLARA, "Clara")], next_cursor: null }),
    [`PUT /api/v1/groups/${ANALYSTS}/members/${CLARA}`]: () => {
      analysts = [...analysts, person(CLARA, "Clara")];
      return new Response(null, { status: 204 });
    },
    [`DELETE /api/v1/groups/${ANALYSTS}/members/${BRUNO}`]: () => {
      analysts = analysts.filter((member) => member.id !== BRUNO);
      return new Response(null, { status: 204 });
    },
    "GET /api/v1/admin/settings": () => json({ workspace_creation: creation, etag: ETAG }),
    "PATCH /api/v1/admin/settings": async (request) => {
      creation = ((await request.json()) as { workspace_creation: string }).workspace_creation;
      return json({ workspace_creation: creation, etag: 'W/"4"' });
    },
    "GET /api/v1/admin/workspaces": () =>
      json({
        items: [
          {
            id: "00000000-0000-4000-8000-0000000000e1",
            name: "Amina (personal)",
            is_personal: true,
            administrators: [{ principal_id: BRUNO, principal_type: "user", name: "Amina" }],
            member_count: 1,
          },
          {
            id: "00000000-0000-4000-8000-0000000000e2",
            name: "Sales team",
            is_personal: false,
            administrators: [
              { principal_id: ANALYSTS, principal_type: "group", name: "Analysts" },
              { principal_id: BRUNO, principal_type: "user", name: "Bruno" },
            ],
            member_count: 1204,
          },
        ],
        next_cursor: null,
      }),
    ...change,
  });
}

function sent(requests: Request[], method: string, path: string) {
  return requests.filter(
    (request) => request.method === method && new URL(request.url).pathname === path,
  );
}

beforeEach(() => {
  setUp();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("sections", () => {
  it("has a tab per section, each at its own address and title [FR-WS-020] [FR-WS-022]", async () => {
    stubs();
    const { router } = renderApp("/admin/users");
    await screen.findByRole("table", { name: "Users of the platform" });
    screen.getByRole("tab", { name: "Users" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(router.state.location.pathname).toBe("/admin/groups");
    expect(await screen.findByRole("table", { name: "Groups of the platform" })).toBeTruthy();
    await waitFor(() => {
      expect(document.title).toBe("Groups · Platform administration · DataLab");
    });
    await userEvent.keyboard("{ArrowRight}");
    expect(router.state.location.pathname).toBe("/admin/workspaces");
    expect(await screen.findByRole("table", { name: /^Workspaces of the platform/u })).toBeTruthy();
  });
});

describe("groups", () => {
  it("lists local and identity-provider groups; only local ones can be changed [FR-WS-020]", async () => {
    stubs();
    renderApp("/admin/groups");
    const table = await screen.findByRole("table", { name: "Groups of the platform" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((row) => within(row).getAllByRole("cell")[1]?.textContent)).toEqual([
      "Local",
      "Identity provider",
    ]);
    expect(screen.getByRole("button", { name: "Rename Analysts" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Delete Analysts" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Rename Sales (SSO)" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete Sales (SSO)" })).toBeNull();
    expect(screen.getByRole("button", { name: "Members of Sales (SSO)" })).toBeTruthy();
  });

  it("creates a group, and refuses an empty name [FR-WS-020]", async () => {
    const stub = stubs();
    renderApp("/admin/groups");
    await userEvent.click(await screen.findByRole("button", { name: "New group" }));
    const dialog = screen.getByRole("dialog", { name: "New group" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(within(dialog).getByText("Enter a name.")).toBeTruthy();
    expect(sent(stub.requests, "POST", "/api/v1/groups")).toHaveLength(0);
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), " Finance ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await screen.findByText("The group Finance is created.")).toBeTruthy();
    const [request] = sent(stub.requests, "POST", "/api/v1/groups");
    expect(await request?.json()).toEqual({ name: "Finance" });
    expect(await screen.findByRole("cell", { name: "Finance" })).toBeTruthy();
  });

  it("says why a group was not created, with its reference [FR-WS-020]", async () => {
    stubs({ "POST /api/v1/groups": () => problem(409, "conflict") });
    renderApp("/admin/groups");
    await userEvent.click(await screen.findByRole("button", { name: "New group" }));
    const dialog = screen.getByRole("dialog", { name: "New group" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "Analysts");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await within(dialog).findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    expect(within(dialog).getByText("The group was not changed.")).toBeTruthy();
  });

  it("renames a local group and deletes it after stating the consequences [FR-WS-020]", async () => {
    const stub = stubs();
    renderApp("/admin/groups");
    await userEvent.click(await screen.findByRole("button", { name: "Rename Analysts" }));
    const rename = screen.getByRole("dialog", { name: "Rename Analysts" });
    const name = within(rename).getByRole("textbox", { name: "Name" });
    await userEvent.clear(name);
    await userEvent.type(name, "Analysts EMEA");
    await userEvent.click(within(rename).getByRole("button", { name: "Save" }));
    expect(await screen.findByText("The group is now named Analysts EMEA.")).toBeTruthy();
    await userEvent.click(await screen.findByRole("button", { name: "Delete Analysts EMEA" }));
    const confirm = screen.getByRole("dialog", { name: "Delete the group Analysts EMEA?" });
    expect(within(confirm).getByText(/lose the roles the group gave them/u)).toBeTruthy();
    await userEvent.click(within(confirm).getByRole("button", { name: "Delete group" }));
    expect(await screen.findByText("The group Analysts EMEA is deleted.")).toBeTruthy();
    expect(sent(stub.requests, "DELETE", `/api/v1/groups/${ANALYSTS}`)).toHaveLength(1);
    await waitFor(() => {
      expect(screen.queryByRole("cell", { name: "Analysts EMEA" })).toBeNull();
    });
  });

  it("adds and removes the members of a local group [FR-WS-020]", async () => {
    const stub = stubs();
    renderApp("/admin/groups");
    await userEvent.click(await screen.findByRole("button", { name: "Members of Analysts" }));
    const dialog = screen.getByRole("dialog", { name: "Members of Analysts" });
    expect(await within(dialog).findByRole("cell", { name: "Bruno" })).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(within(dialog).getByText("Choose a user.")).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Add a member" }));
    // Only people not in the group yet.
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Clara (clara@example.test)",
    ]);
    await userEvent.click(screen.getByRole("option", { name: "Clara (clara@example.test)" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(await within(dialog).findByText("Clara is added to the group.")).toBeTruthy();
    expect(await within(dialog).findByRole("cell", { name: "Clara" })).toBeTruthy();
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Remove Bruno from the group" }),
    );
    expect(await within(dialog).findByText("Bruno is removed from the group.")).toBeTruthy();
    expect(sent(stub.requests, "PUT", `/api/v1/groups/${ANALYSTS}/members/${CLARA}`)).toHaveLength(
      1,
    );
    expect(
      sent(stub.requests, "DELETE", `/api/v1/groups/${ANALYSTS}/members/${BRUNO}`),
    ).toHaveLength(1);
  });

  it("shows a group from the identity provider read-only [FR-WS-020]", async () => {
    stubs();
    renderApp("/admin/groups");
    await userEvent.click(await screen.findByRole("button", { name: "Members of Sales (SSO)" }));
    const dialog = screen.getByRole("dialog", { name: "Members of Sales (SSO)" });
    expect(await within(dialog).findByRole("cell", { name: "Clara" })).toBeTruthy();
    expect(within(dialog).getByText(/comes from the identity provider/u)).toBeTruthy();
    expect(within(dialog).queryByRole("combobox")).toBeNull();
    expect(within(dialog).queryByRole("button", { name: /^Remove/u })).toBeNull();
  });

  it("says when there is no group yet [FR-WS-020]", async () => {
    stubs({ "GET /api/v1/groups": () => json({ items: [], next_cursor: null }) });
    renderApp("/admin/groups");
    expect(
      await screen.findByText("No group yet. Create one to give several people a role at once."),
    ).toBeTruthy();
  });
});

describe("workspaces", () => {
  it("states the effect of who may create workspaces before saving it [FR-WS-022]", async () => {
    const stub = stubs();
    renderApp("/admin/workspaces");
    const group = await screen.findByRole("radiogroup", { name: "Who may create workspaces" });
    const admins = within(group).getByRole<HTMLInputElement>("radio", {
      name: "Platform administrators only",
    });
    expect(admins.checked).toBe(true);
    const save = screen.getByRole<HTMLButtonElement>("button", { name: "Save" });
    expect(save.disabled).toBe(true);
    expect(screen.getByText(/Only platform administrators see New workspace/u)).toBeTruthy();
    await userEvent.click(within(group).getByRole("radio", { name: "Every user" }));
    expect(screen.getByText(/Every active user sees New workspace/u)).toBeTruthy();
    expect(sent(stub.requests, "PATCH", "/api/v1/admin/settings")).toHaveLength(0);
    await userEvent.click(save);
    expect(await screen.findByText("The setting is saved.")).toBeTruthy();
    const [request] = sent(stub.requests, "PATCH", "/api/v1/admin/settings");
    expect(request?.headers.get("If-Match")).toBe(ETAG);
    expect(await request?.json()).toEqual({ workspace_creation: "everyone" });
    // The profile is read again: its flag follows the setting.
    await waitFor(() => {
      expect(sent(stub.requests, "GET", "/api/v1/me").length).toBeGreaterThan(1);
    });
  });

  it("says why the setting was not saved, with its reference [FR-WS-022]", async () => {
    stubs({ "PATCH /api/v1/admin/settings": () => problem(412, "precondition_failed") });
    renderApp("/admin/workspaces");
    await userEvent.click(await screen.findByRole("radio", { name: "Every user" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    expect(screen.getByText("The setting was not saved.")).toBeTruthy();
  });

  it("lists every workspace with its administrators and members, never its content [FR-WS-022]", async () => {
    const stub = stubs();
    renderApp("/admin/workspaces");
    const table = await screen.findByRole("table", { name: /^Workspaces of the platform/u });
    const rows = within(table)
      .getAllByRole("row")
      .slice(1)
      .map((row) =>
        within(row)
          .getAllByRole("cell")
          .map((cell) => cell.textContent),
      );
    expect(rows).toEqual([
      ["Sales team", "Shared", "Analysts (group), Bruno", "1,204"],
      ["Amina (personal)", "Personal", "Amina", "1"],
    ]);
    const paths = stub.requests.map((request) => new URL(request.url).pathname);
    expect(paths.some((path) => /folders|objects/u.test(path))).toBe(false);
  });
});

describe("in French, and accessibility", () => {
  it("is translated into French [FR-WS-020] [FR-WS-022]", async () => {
    stubs({
      "GET /api/v1/me": () => json({ ...ADMIN, preferences: { language: "fr" } }),
    });
    renderApp("/admin/workspaces");
    expect(
      await screen.findByRole("radiogroup", { name: "Qui peut créer des espaces de travail" }),
    ).toBeTruthy();
    // Numbers follow the regional format, not the language.
    expect(await screen.findByRole("cell", { name: "Partagé" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Groupes" })).toBeTruthy();
  });

  it("has no automatic accessibility violation, in both themes [NFR-USE-002] [FR-WS-020] [FR-WS-022]", async () => {
    stubs();
    const { router } = renderApp("/admin/groups");
    await screen.findByRole("table", { name: "Groups of the platform" });
    const check = async () => {
      delete document.documentElement.dataset.theme;
      expect(await axe(document.body)).toEqual([]);
      document.documentElement.dataset.theme = "dark";
      expect(await axe(document.body)).toEqual([]);
    };
    await check();
    await userEvent.click(screen.getByRole("button", { name: "Members of Analysts" }));
    await screen.findByRole("cell", { name: "Bruno" });
    await check();
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete Analysts" }));
    await check();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await router.navigate("/admin/workspaces");
    await screen.findByRole("table", { name: /^Workspaces of the platform/u });
    await check();
  });
});
