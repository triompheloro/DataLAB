// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// The members tab of SCR-ADM-01 (FR-WS-023) and the Share dialog of SCR-SHELL-05 (FR-WS-032),
// against a stub API (WP-M1-18).
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "./axe.js";
import { type Handler, json, problem, profile, renderApp, SALES, serve, setUp } from "./harness.js";

const AMINA = "00000000-0000-4000-8000-0000000000aa";
const LIN = "00000000-0000-4000-8000-0000000000bb";
const NOOR = "00000000-0000-4000-8000-0000000000cc";
const ANALYSTS = "00000000-0000-4000-8000-0000000000dd";
const ARCHIVE = "00000000-0000-4000-8000-00000000f001";
const PRIVATE = "00000000-0000-4000-8000-00000000f002";
const REPORT = "00000000-0000-4000-8000-00000000d001";
const MEMBERS_PATH = `/api/v1/workspaces/${SALES}/members`;
const ADMIN = profile({
  workspaces: [{ id: SALES, name: "Sales team", is_personal: false, role: "administrator" }],
});

type Role = "viewer" | "editor" | "administrator";
const member = (id: string, name: string, role: Role, type = "user") => ({
  principal_id: id,
  principal_type: type,
  name,
  role,
});
const person = (id: string, name: string, status = "active") => ({
  id,
  email: `${name.toLowerCase().split(" ")[0] ?? ""}@example.test`,
  display_name: name,
  status,
  is_platform_admin: false,
});

function folder(id: string, name: string, parent: string | null = null) {
  return {
    id,
    name,
    workspace_id: SALES,
    parent_id: parent,
    link: `/w/${SALES}/f/${id}`,
    etag: 'W/"1"',
    my_permission: "manage",
  };
}

const REPORT_OBJECT = {
  id: REPORT,
  name: "quarterly",
  type: "dataset",
  workspace_id: SALES,
  folder_id: ARCHIVE,
  description: "",
  tags: [],
  owner_id: AMINA,
  created_at: "2026-11-01T09:00:00Z",
  updated_at: "2026-11-21T10:00:00Z",
  link: `/w/${SALES}/datasets/${REPORT}`,
  etag: 'W/"3"',
  my_permission: "manage",
  my_capabilities: [],
};

function stubs(change: Record<string, Handler> = {}, me = ADMIN) {
  let members = [member(AMINA, "Amina Moreau", "administrator"), member(LIN, "Lin Chen", "editor")];
  const stub = serve({
    "GET /api/v1/me": () => json(me),
    [`GET ${MEMBERS_PATH}`]: () => json({ items: members }),
    [`PUT ${MEMBERS_PATH}/${NOOR}`]: async (request) => {
      const body = (await request.json()) as { role: Role };
      members = [...members, member(NOOR, "Noor Haddad", body.role)];
      return json(members.at(-1));
    },
    [`PUT ${MEMBERS_PATH}/${LIN}`]: async (request) => {
      const body = (await request.json()) as { role: Role };
      members = members.map((found) =>
        found.principal_id === LIN ? { ...found, role: body.role } : found,
      );
      return json(members[1]);
    },
    [`DELETE ${MEMBERS_PATH}/${LIN}`]: () => {
      members = members.filter((found) => found.principal_id !== LIN);
      return new Response(null, { status: 204 });
    },
    "GET /api/v1/users": () =>
      json({
        items: [
          person(AMINA, "Amina Moreau"),
          person(LIN, "Lin Chen"),
          person(NOOR, "Noor Haddad"),
          person("00000000-0000-4000-8000-0000000000ee", "Old Timer", "deactivated"),
        ],
      }),
    "GET /api/v1/groups": () =>
      json({ items: [{ id: ANALYSTS, name: "Analysts", origin: "local" }] }),
    "GET /api/v1/folders": (request) =>
      json({
        items:
          new URL(request.url).searchParams.get("parent_id") === null
            ? [folder(ARCHIVE, "Archive")]
            : [],
      }),
    [`GET /api/v1/folders/${ARCHIVE}`]: () => json(folder(ARCHIVE, "Archive")),
    [`GET /api/v1/folders/${PRIVATE}`]: () => json(folder(PRIVATE, "Private", ARCHIVE)),
    "GET /api/v1/objects": (request) =>
      json({
        items:
          new URL(request.url).searchParams.get("folder_id") === ARCHIVE ? [REPORT_OBJECT] : [],
      }),
    "GET /api/v1/me/favourites": () => json({ items: [] }),
    ...change,
  });
  return stub;
}

function sent(requests: Request[], method: string, path: string) {
  return requests.filter(
    (request) => request.method === method && new URL(request.url).pathname === path,
  );
}

function rows() {
  const table = screen.getByRole("table", { name: "Members of the workspace" });
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row).getAllByRole("cell")[0]?.textContent);
}

beforeEach(() => {
  setUp();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("members tab", () => {
  it("lists members by name with their role, and filters them [FR-WS-023]", async () => {
    stubs();
    renderApp(`/w/${SALES}/settings/members`);
    await screen.findByRole("table", { name: "Members of the workspace" });
    expect(rows()).toEqual(["Amina Moreau", "Lin Chen"]);
    expect(screen.getByRole("tab", { name: "Members", selected: true })).toBeTruthy();
    await userEvent.type(screen.getByRole("searchbox", { name: "Filter by name" }), "lin");
    expect(rows()).toEqual(["Lin Chen"]);
    await userEvent.clear(screen.getByRole("searchbox", { name: "Filter by name" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Filter by name" }), "zz");
    expect(screen.getByText("No member matches this filter.")).toBeTruthy();
  });

  it("shows the last administrator before the server refuses: no role change, no removal [FR-WS-023]", async () => {
    stubs();
    renderApp(`/w/${SALES}/settings/members`);
    await screen.findByRole("table", { name: "Members of the workspace" });
    expect(screen.getByText(/the last one can be neither demoted nor removed/u)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Remove Amina Moreau" })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Role of Amina Moreau" })).toBeNull();
    expect(screen.getByRole("button", { name: "Remove Lin Chen" })).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "Role of Lin Chen" })).toBeTruthy();
  });

  it("changes a role in place and reads the profile again, so it applies without sign-out [FR-WS-023]", async () => {
    const { requests } = stubs();
    renderApp(`/w/${SALES}/settings/members`);
    await userEvent.click(await screen.findByRole("combobox", { name: "Role of Lin Chen" }));
    await userEvent.click(screen.getByRole("option", { name: "Viewer" }));
    expect(await screen.findByText("Lin Chen is now Viewer.")).toBeTruthy();
    const [put] = sent(requests, "PUT", `${MEMBERS_PATH}/${LIN}`);
    expect(await put?.json()).toEqual({ principal_type: "user", role: "viewer" });
    await waitFor(() => {
      expect(sent(requests, "GET", "/api/v1/me").length).toBeGreaterThan(1);
    });
  });

  it("adds a person of the directory with a role, offering only active non-members and groups [FR-WS-023]", async () => {
    const { requests } = stubs();
    renderApp(`/w/${SALES}/settings/members`);
    await userEvent.click(await screen.findByRole("combobox", { name: "Add people or groups" }));
    const offered = screen.getAllByRole("option").map((option) => option.textContent);
    expect(offered).toEqual(["Noor Haddad (noor@example.test)", "Analysts (group)"]);
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.getByText("Choose a person or a group.")).toBeTruthy();
    expect(sent(requests, "PUT", `${MEMBERS_PATH}/${NOOR}`)).toEqual([]);

    await userEvent.click(screen.getByRole("combobox", { name: "Add people or groups" }));
    await userEvent.click(screen.getByRole("option", { name: "Noor Haddad (noor@example.test)" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Role" }));
    await userEvent.click(screen.getByRole("option", { name: "Editor" }));
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("Noor Haddad is added.")).toBeTruthy();
    const [put] = sent(requests, "PUT", `${MEMBERS_PATH}/${NOOR}`);
    expect(await put?.json()).toEqual({ principal_type: "user", role: "editor" });
    await waitFor(() => {
      expect(rows()).toEqual(["Amina Moreau", "Lin Chen", "Noor Haddad"]);
    });
  });

  it("removes a member, and shows the server's refusal as it is [FR-WS-023]", async () => {
    stubs({
      [`PUT ${MEMBERS_PATH}/${LIN}`]: () =>
        problem(409, "last_administrator", { title: "A workspace keeps one administrator." }),
    });
    renderApp(`/w/${SALES}/settings/members`);
    await userEvent.click(await screen.findByRole("combobox", { name: "Role of Lin Chen" }));
    await userEvent.click(screen.getByRole("option", { name: "Administrator" }));
    expect((await screen.findByRole("alert")).textContent).toContain(
      "A workspace keeps one administrator.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Remove Lin Chen" }));
    expect(await screen.findByText("Lin Chen is removed.")).toBeTruthy();
    await waitFor(() => {
      expect(rows()).toEqual(["Amina Moreau"]);
    });
  });

  it("shows the list only to a member who is not an administrator [FR-WS-023]", async () => {
    const { requests } = stubs({}, profile());
    renderApp(`/w/${SALES}/settings/members`);
    await screen.findByRole("table", { name: "Members of the workspace" });
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Remove/u })).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Actions" })).toBeNull();
    expect(screen.getAllByRole("cell", { name: "Editor" })).toHaveLength(1);
    expect(sent(requests, "GET", "/api/v1/users")).toEqual([]);
  });

  it("shows loading, then an error with retry [FR-WS-023]", async () => {
    let fail = true;
    stubs({
      [`GET ${MEMBERS_PATH}`]: () =>
        fail
          ? problem(500, "internal")
          : json({ items: [member(AMINA, "Amina Moreau", "administrator")] }),
    });
    renderApp(`/w/${SALES}/settings/members`);
    const retry = await screen.findByRole("button", { name: "Try again" });
    fail = false;
    await userEvent.click(retry);
    await screen.findByRole("table", { name: "Members of the workspace" });
    expect(rows()).toEqual(["Amina Moreau"]);
  });

  it("has no automatic accessibility violation [FR-WS-023]", async () => {
    stubs();
    const { container } = renderApp(`/w/${SALES}/settings/members`);
    await screen.findByRole("table", { name: "Members of the workspace" });
    expect(await axe(container)).toEqual([]);
  });
});

async function openShare(name: string, path = `/w/${SALES}/f/${ARCHIVE}`) {
  renderApp(path);
  await userEvent.click(await screen.findByRole("button", { name: `Actions for ${name}` }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Share" }));
  return screen.findByRole("dialog", { name: `Share “${name}”` });
}

function lines(dialog: HTMLElement) {
  return within(dialog)
    .getAllByRole("listitem")
    .map((line) => line.textContent.replace(/\s+/gu, " ").trim());
}

describe("share dialog", () => {
  it("explains each access line by its origin, and offers removal only for direct grants [FR-WS-032]", async () => {
    stubs({
      [`GET ${MEMBERS_PATH}`]: () =>
        json({
          items: [
            member(AMINA, "Amina Moreau", "administrator"),
            member(LIN, "Lin Chen", "editor"),
            member(NOOR, "Noor Haddad", "viewer"),
          ],
        }),
      [`GET /api/v1/objects/${REPORT}/permissions`]: () =>
        json({
          items: [{ principal_id: LIN, principal_type: "user", level: "manage" }],
          etag: 'W/"3"',
        }),
      [`GET /api/v1/folders/${ARCHIVE}/permissions`]: () =>
        json({
          items: [{ principal_id: ANALYSTS, principal_type: "group", level: "view" }],
          etag: 'W/"1"',
        }),
    });
    const dialog = await openShare("quarterly");
    await within(dialog).findByText("Who has access");
    expect(lines(dialog)).toEqual([
      "Amina MoreauOwner",
      expect.stringMatching(/^Lin Chen.*direct.*Remove$/u),
      "Analysts (group)Can viewfrom folder Archive",
      "Administrators of the workspaceCan managefrom workspace",
      "Editors of the workspaceCan editfrom workspace",
      "Viewers of the workspaceCan view the published versionfrom workspace",
    ]);
    expect(within(dialog).getAllByRole("button", { name: /^Remove access/u })).toHaveLength(1);
    expect(
      within(dialog).getByRole("link", { name: "from folder Archive" }).getAttribute("href"),
    ).toBe(`/w/${SALES}/f/${ARCHIVE}`);
    expect(
      within(dialog)
        .getAllByRole("link", { name: "from workspace" })
        .map((link) => link.getAttribute("href")),
    ).toEqual(Array.from({ length: 3 }, () => `/w/${SALES}/settings/members`));
  });

  it("names the folder without anyone when its grants may not be read [FR-WS-032]", async () => {
    stubs({
      [`GET /api/v1/objects/${REPORT}/permissions`]: () => json({ items: [], etag: 'W/"3"' }),
      [`GET /api/v1/folders/${ARCHIVE}/permissions`]: () => problem(403, "permission_denied"),
    });
    const dialog = await openShare("quarterly");
    expect(
      await within(dialog).findByRole("link", { name: "Access may also be set on folder Archive" }),
    ).toBeTruthy();
    expect(within(dialog).queryByText(/Analysts/u)).toBeNull();
  });

  it("adds, changes and removes a direct grant by replacing the list against its version [FR-WS-032]", async () => {
    let grants: { principal_id: string; principal_type: string; level: string }[] = [];
    let version = 3;
    const { requests } = stubs({
      [`GET /api/v1/objects/${REPORT}/permissions`]: () =>
        json({ items: grants, etag: `W/"${String(version)}"` }),
      [`PUT /api/v1/objects/${REPORT}/permissions`]: async (request) => {
        grants = ((await request.json()) as { items: typeof grants }).items;
        version += 1;
        return json({ items: grants, etag: `W/"${String(version)}"` });
      },
      [`GET /api/v1/folders/${ARCHIVE}/permissions`]: () => json({ items: [], etag: 'W/"1"' }),
    });
    const dialog = await openShare("quarterly");
    await userEvent.click(
      await within(dialog).findByRole("combobox", { name: "Add people or groups" }),
    );
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Amina Moreau",
      "Lin Chen",
    ]);
    await userEvent.click(screen.getByRole("option", { name: "Lin Chen" }));
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Level" }));
    await userEvent.click(screen.getByRole("option", { name: "Can edit" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(await within(dialog).findByText("Lin Chen has access.")).toBeTruthy();
    const [first] = sent(requests, "PUT", `/api/v1/objects/${REPORT}/permissions`);
    expect(first?.headers.get("If-Match")).toBe('W/"3"');
    expect(await first?.json()).toEqual({
      items: [{ principal_id: LIN, principal_type: "user", level: "edit" }],
    });

    await userEvent.click(
      await within(dialog).findByRole("combobox", { name: "Level of Lin Chen" }),
    );
    await userEvent.click(screen.getByRole("option", { name: "Can manage" }));
    expect(await within(dialog).findByText("The access of Lin Chen is changed.")).toBeTruthy();
    await waitFor(() => {
      expect(sent(requests, "PUT", `/api/v1/objects/${REPORT}/permissions`)).toHaveLength(2);
    });
    expect(
      sent(requests, "PUT", `/api/v1/objects/${REPORT}/permissions`)[1]?.headers.get("If-Match"),
    ).toBe('W/"4"');

    await userEvent.click(
      within(dialog).getByRole("button", { name: "Remove access of Lin Chen" }),
    );
    expect(await within(dialog).findByText("Lin Chen no longer has direct access.")).toBeTruthy();
    expect(grants).toEqual([]);
  });

  it("shows a conflict as the server states it [FR-WS-032]", async () => {
    stubs({
      [`GET /api/v1/objects/${REPORT}/permissions`]: () => json({ items: [], etag: 'W/"3"' }),
      [`PUT /api/v1/objects/${REPORT}/permissions`]: () =>
        problem(412, "precondition_failed", { title: "Someone changed this access meanwhile." }),
      [`GET /api/v1/folders/${ARCHIVE}/permissions`]: () => json({ items: [], etag: 'W/"1"' }),
    });
    const dialog = await openShare("quarterly");
    await userEvent.click(
      await within(dialog).findByRole("combobox", { name: "Add people or groups" }),
    );
    await userEvent.click(screen.getByRole("option", { name: "Lin Chen" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    expect((await within(dialog).findByRole("alert")).textContent).toContain(
      "Someone changed this access meanwhile.",
    );
  });

  it("shares a folder of the root, which has no enclosing folder, and copies its link [FR-WS-032]", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    stubs({
      [`GET /api/v1/folders/${ARCHIVE}/permissions`]: () => json({ items: [], etag: 'W/"1"' }),
    });
    const dialog = await openShare("Archive", `/w/${SALES}`);
    await within(dialog).findByText("Who has access");
    expect(lines(dialog)).toEqual([
      "Administrators of the workspaceCan managefrom workspace",
      "Editors of the workspaceCan editfrom workspace",
    ]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Copy link" }));
    expect(writeText).toHaveBeenCalledWith(`https://datalab.test/w/${SALES}/f/${ARCHIVE}`);
    expect(await within(dialog).findByText("Link copied.")).toBeTruthy();
  });

  it("is not offered without manage permission [FR-WS-032]", async () => {
    stubs({
      "GET /api/v1/objects": () => json({ items: [{ ...REPORT_OBJECT, my_permission: "edit" }] }),
    });
    renderApp(`/w/${SALES}/f/${ARCHIVE}`);
    await userEvent.click(await screen.findByRole("button", { name: "Actions for quarterly" }));
    expect(screen.queryByRole("menuitem", { name: "Share" })).toBeNull();
  });

  it("works by keyboard, returns focus, and has no automatic accessibility violation [FR-WS-032]", async () => {
    stubs({
      [`GET /api/v1/objects/${REPORT}/permissions`]: () => json({ items: [], etag: 'W/"3"' }),
      [`GET /api/v1/folders/${ARCHIVE}/permissions`]: () => json({ items: [], etag: 'W/"1"' }),
    });
    const dialog = await openShare("quarterly");
    await within(dialog).findByText("Who has access");
    expect(await axe(dialog)).toEqual([]);
    await userEvent.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Actions for quarterly");
  });
});
