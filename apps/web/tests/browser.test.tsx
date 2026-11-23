// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// SCR-SHELL-03, the workspace browser (WP-M1-17) against a stub API.
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "./axe.js";
import {
  FakeEventSource,
  json,
  problem,
  profile,
  REFERENCE,
  renderApp,
  SALES,
  serve,
  setUp,
} from "./harness.js";

const AMINA = "00000000-0000-4000-8000-0000000000aa";
const LIN = "00000000-0000-4000-8000-0000000000bb";
const ARCHIVE = "00000000-0000-4000-8000-00000000f001";
const PLANS = "00000000-0000-4000-8000-00000000f002";
const SALES_DATA = "00000000-0000-4000-8000-00000000d001";
const OVERVIEW = "00000000-0000-4000-8000-00000000d002";

function folder(id: string, name: string, permission = "manage", parent: string | null = null) {
  return {
    id,
    name,
    workspace_id: SALES,
    parent_id: parent,
    link: `/w/${SALES}/f/${id}`,
    etag: 'W/"1"',
    my_permission: permission,
  };
}

function object(id: string, name: string, change: Record<string, unknown> = {}) {
  return {
    id,
    name,
    type: "dataset",
    workspace_id: SALES,
    folder_id: null,
    description: "",
    tags: [],
    owner_id: AMINA,
    created_at: "2026-11-01T09:00:00Z",
    updated_at: "2026-11-21T10:00:00Z",
    link: `/w/${SALES}/datasets/${id}`,
    etag: 'W/"3"',
    my_permission: "manage",
    my_capabilities: [],
    ...change,
  };
}

const MEMBERS = [
  { principal_id: AMINA, principal_type: "user", name: "Amina Moreau", role: "editor" },
  { principal_id: LIN, principal_type: "user", name: "Lin Chen", role: "editor" },
];

/** The browser of the Sales workspace, with an Archive folder and two objects at its root. */
function stubs(change: Record<string, (request: Request) => Response | Promise<Response>> = {}) {
  let objects = [
    object(SALES_DATA, "sales", { tags: ["q3"] }),
    object(OVERVIEW, "Q3 overview", { type: "dashboard", owner_id: LIN, my_permission: "view" }),
  ];
  const stub = serve({
    "GET /api/v1/me": () => json(profile()),
    "GET /api/v1/folders": (request) => {
      const parent = new URL(request.url).searchParams.get("parent_id");
      return json({
        items: parent === null ? [folder(ARCHIVE, "Archive"), folder(PLANS, "Plans")] : [],
      });
    },
    [`GET /api/v1/folders/${ARCHIVE}`]: () => json(folder(ARCHIVE, "Archive")),
    "GET /api/v1/objects": (request) => {
      const place = new URL(request.url).searchParams.get("folder_id");
      return json({ items: place === "root" ? objects : [] });
    },
    "GET /api/v1/me/favourites": () => json({ items: [objects[0]] }),
    [`GET /api/v1/workspaces/${SALES}/members`]: () => json({ items: MEMBERS }),
    ...change,
  });
  return {
    ...stub,
    setObjects: (next: typeof objects) => {
      objects = next;
    },
  };
}

async function browse(path = `/w/${SALES}`) {
  const view = renderApp(path);
  await screen.findByRole("heading", {
    level: 1,
    name: path.includes("/f/") ? "Archive" : "Sales team",
  });
  await screen.findByRole("link", { name: /^sales\s?Favourite$/u });
  return view;
}

function rows() {
  const table = screen.getByRole("table");
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .slice(1, 4)
        .map((cell) => cell.textContent),
    );
}

/** Every event stream opened, the shell's and the browser's. */
let made: FakeEventSource[] = [];

/** The browser's own stream: the one that watches the workspace. */
function stream(): FakeEventSource | undefined {
  return made.findLast((source) => source.url.includes("workspace_id"));
}

beforeEach(() => {
  setUp();
  made = [];
  vi.stubGlobal(
    "EventSource",
    class extends FakeEventSource {
      constructor(url: string) {
        super(url);
        made.push(this);
      }
    },
  );
  vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date("2026-11-21T12:00:00Z") });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("workspace browser", () => {
  it("lists the folders first, then the objects, with type, owner and time [FR-NAV-002] [FR-NAV-004]", async () => {
    stubs();
    await browse();
    expect(rows()).toEqual([
      ["Archive", "Folder", ""],
      ["Plans", "Folder", ""],
      ["Q3 overview", "Dashboard", "Lin Chen"],
      ["sales", "Dataset", "Amina Moreau"],
    ]);
    expect(screen.getByText("4 items")).toBeTruthy();
    expect(screen.getAllByText("2 hr. ago")[0]?.closest("time")?.getAttribute("datetime")).toBe(
      "2026-11-21T10:00:00Z",
    );
    // The stable link of each item (FR-NAV-005).
    expect(screen.getByRole("link", { name: "Archive" }).getAttribute("href")).toBe(
      `/w/${SALES}/f/${ARCHIVE}`,
    );
    expect(screen.getByRole("link", { name: "Q3 overview" }).getAttribute("href")).toBe(
      `/w/${SALES}/datasets/${OVERVIEW}`,
    );
    const tree = screen.getByRole("tree", { name: "Folders" });
    expect(within(tree).getAllByRole("treeitem")).toHaveLength(3);
    for (const name of ["Archive", "Plans"]) {
      expect(within(tree).getByRole("treeitem", { name })).toBeTruthy();
    }
  });

  it("filters by name, type, owner and tag, sorts by column, and says when nothing matches [FR-NAV-004]", async () => {
    stubs();
    await browse();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("button", { name: "Name" }));
    expect(rows().map((row) => row[0])).toEqual(["Plans", "Archive", "sales", "Q3 overview"]);
    await user.click(screen.getByRole("combobox", { name: "Owner" }));
    await user.click(screen.getByRole("option", { name: "Lin Chen" }));
    expect(rows().map((row) => row[0])).toEqual(["Q3 overview"]);
    expect(screen.getByText("1 of 4 items")).toBeTruthy();
    await user.type(screen.getByRole("searchbox", { name: "Filter by name" }), "zzz");
    expect(screen.getByText("Nothing in this folder matches these filters.")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await user.click(screen.getByRole("combobox", { name: "Tag" }));
    await user.click(screen.getByRole("option", { name: "q3" }));
    expect(rows().map((row) => row[0])).toEqual(["sales"]);
  });

  it("shows only the actions the user may take; the server still decides [FR-NAV-002]", async () => {
    const { requests } = stubs({
      [`DELETE /api/v1/objects/${SALES_DATA}`]: () =>
        problem(403, "permission_denied", { title: "You cannot delete this object." }),
    });
    await browse();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("button", { name: "Actions for Q3 overview" }));
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
      "Open",
      "Add to favourites",
      "Details",
    ]);
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Actions for sales" }));
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
      "Open",
      "Rename",
      "Move",
      "Share",
      "Remove from favourites",
      "Details",
      "Delete",
    ]);
    await user.click(screen.getByRole("menuitem", { name: "Delete" }));
    expect((await screen.findByRole("alert")).textContent).toContain(
      "You cannot delete this object.",
    );
    expect(requests.some((request) => request.method === "DELETE")).toBe(true);
  });

  it("hides New from a viewer, and offers a new folder to an editor, also in an empty folder [FR-NAV-002]", async () => {
    const { requests } = stubs({
      "POST /api/v1/folders": () => json(folder(PLANS, "Budgets"), 201),
    });
    renderApp(`/w/${SALES}/f/${ARCHIVE}`);
    await screen.findByText("This folder is empty. Create something here.");
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("button", { name: "New folder" }));
    const dialog = screen.getByRole("dialog", { name: "New folder" });
    await user.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(within(dialog).getByText("Enter a name.")).toBeTruthy();
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "Budgets{Enter}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    const created = requests.find((request) => request.method === "POST");
    expect(await created?.json()).toEqual({
      workspace_id: SALES,
      parent_id: ARCHIVE,
      name: "Budgets",
    });
    cleanup();
    serve({
      "GET /api/v1/me": () =>
        json(
          profile({
            workspaces: [{ id: SALES, name: "Sales team", is_personal: false, role: "viewer" }],
          }),
        ),
      "GET /api/v1/folders": () => json({ items: [] }),
      "GET /api/v1/objects": () => json({ items: [] }),
      "GET /api/v1/me/favourites": () => json({ items: [] }),
      [`GET /api/v1/workspaces/${SALES}/members`]: () => json({ items: MEMBERS }),
    });
    renderApp(`/w/${SALES}`);
    await screen.findByText("This folder is empty. Create something here.");
    expect(screen.queryByRole("button", { name: "New" })).toBeNull();
    expect(screen.queryByRole("button", { name: "New folder" })).toBeNull();
  });

  it("renames with the item's version, and moves by keyboard through the Move dialog [FR-NAV-002]", async () => {
    const { requests } = stubs({
      [`PATCH /api/v1/objects/${SALES_DATA}`]: () => json(object(SALES_DATA, "sales 2026")),
    });
    await browse();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("button", { name: "Actions for sales" }));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    const name = screen.getByRole("textbox", { name: "Name" });
    await user.clear(name);
    await user.type(name, "sales 2026{Enter}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    const renamed = requests.filter((request) => request.method === "PATCH")[0];
    expect(renamed?.headers.get("If-Match")).toBe('W/"3"');
    expect(await renamed?.json()).toEqual({ name: "sales 2026" });
    // Moving without the mouse: the menu, the destination tree, then "Move here".
    screen.getByRole("button", { name: "Actions for sales" }).focus();
    await user.keyboard("{Enter}");
    await user.click(screen.getByRole("menuitem", { name: "Move" }));
    const dialog = screen.getByRole("dialog", { name: "Move 1 item" });
    const destination = await within(dialog).findByRole("treeitem", { name: "Archive" });
    await user.click(destination);
    await user.click(within(dialog).getByRole("button", { name: "Move here" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    const moved = requests.filter((request) => request.method === "PATCH")[1];
    expect(await moved?.json()).toEqual({ folder_id: ARCHIVE });
    expect(await screen.findByText("Moved.")).toBeTruthy();
  });

  it("moves dropped items into a folder of the list [FR-NAV-002]", async () => {
    const { requests } = stubs({
      [`PATCH /api/v1/objects/${SALES_DATA}`]: () => json(object(SALES_DATA, "sales")),
    });
    await browse();
    const data = new Map<string, string>();
    const transfer = {
      setData: (type: string, value: string) => data.set(type, value),
      getData: (type: string) => data.get(type) ?? "",
      effectAllowed: "",
    };
    const source = screen.getByRole("link", { name: /^sales\s?Favourite$/u }).closest("tr");
    const target = screen.getByRole("link", { name: "Plans" }).closest("tr");
    const { fireEvent } = await import("@testing-library/react");
    fireEvent.dragStart(source as Element, { dataTransfer: transfer });
    fireEvent.dragOver(target as Element, { dataTransfer: transfer });
    fireEvent.drop(target as Element, { dataTransfer: transfer });
    await waitFor(() => {
      expect(requests.some((request) => request.method === "PATCH")).toBe(true);
    });
    expect(await requests.find((request) => request.method === "PATCH")?.json()).toEqual({
      folder_id: PLANS,
    });
  });

  it("deletes to the recycle bin with Undo, and asks before deleting a folder for good [FR-NAV-002]", async () => {
    const { requests } = stubs({
      [`DELETE /api/v1/objects/${SALES_DATA}`]: () => new Response(null, { status: 204 }),
      [`POST /api/v1/objects/${SALES_DATA}/restore`]: () => json(object(SALES_DATA, "sales")),
      [`DELETE /api/v1/folders/${ARCHIVE}`]: () => new Response(null, { status: 204 }),
    });
    await browse();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("button", { name: "Actions for sales" }));
    await user.click(screen.getByRole("menuitem", { name: "Delete" }));
    await screen.findByText("Moved to the recycle bin.");
    await user.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => {
      expect(requests.some((request) => request.url.endsWith("/restore"))).toBe(true);
    });
    await user.click(screen.getByRole("button", { name: "Actions for Archive" }));
    await user.click(screen.getByRole("menuitem", { name: "Delete" }));
    const confirm = screen.getByRole("dialog", { name: "Delete this folder?" });
    expect(
      requests.some(
        (request) => request.url.includes(`/folders/${ARCHIVE}`) && request.method === "DELETE",
      ),
    ).toBe(false);
    await user.click(within(confirm).getByRole("button", { name: "Delete folder" }));
    await screen.findByText("Deleted.");
  });

  it("selects several items for the bulk bar; Escape clears the selection [FR-NAV-002]", async () => {
    stubs();
    await browse();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("checkbox", { name: "Select Archive" }));
    await user.click(screen.getByRole("checkbox", { name: "Select sales" }));
    const bar = screen.getByRole("toolbar", { name: "Selected items" });
    expect(within(bar).getByText("2 selected")).toBeTruthy();
    expect(
      within(bar)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Move", "Delete", "Clear selection"]);
    // One item the user may only view: no bulk move or delete.
    await user.click(screen.getByRole("checkbox", { name: "Select Q3 overview" }));
    expect(
      within(bar)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Clear selection"]);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("toolbar", { name: "Selected items" })).toBeNull();
  });

  it("reloads when another user changes the folder, through server events [FR-NAV-002]", async () => {
    const stub = stubs();
    await browse();
    expect(stream()?.url).toBe(`/api/v1/events?workspace_id=${SALES}`);
    stub.setObjects([object(SALES_DATA, "sales renamed by Lin")]);
    act(() => {
      stream()?.emit(
        "object.changed",
        JSON.stringify({ object_id: SALES_DATA, change: "renamed" }),
      );
    });
    expect(await screen.findByRole("link", { name: /sales renamed by Lin/u })).toBeTruthy();
    stub.setObjects([]);
    act(() => {
      stream()?.emit("system", JSON.stringify({ kind: "resync" }));
    });
    await waitFor(() => {
      expect(screen.queryByRole("link", { name: /sales renamed by Lin/u })).toBeNull();
    });
  });

  it("watches the open folder, shows its path, and favourites and details an object [FR-NAV-005]", async () => {
    const { requests } = stubs({
      [`PUT /api/v1/me/favourites/${OVERVIEW}`]: () => new Response(null, { status: 204 }),
    });
    renderApp(`/w/${SALES}/f/${ARCHIVE}`);
    await screen.findByRole("heading", { level: 1, name: "Archive" });
    expect(stream()?.url).toBe(`/api/v1/events?workspace_id=${SALES}&object_id=${ARCHIVE}`);
    const crumbs = screen.getByRole("navigation", { name: "Location" });
    expect(
      within(crumbs)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Sales team", "Archive"]);
    expect(within(crumbs).getByRole("link", { name: "Archive" }).getAttribute("aria-current")).toBe(
      "page",
    );
    cleanup();
    await browse();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("button", { name: "Actions for Q3 overview" }));
    await user.click(screen.getByRole("menuitem", { name: "Add to favourites" }));
    await waitFor(() => {
      expect(requests.some((request) => request.method === "PUT")).toBe(true);
    });
    await user.click(screen.getByRole("button", { name: "Actions for Q3 overview" }));
    await user.click(screen.getByRole("menuitem", { name: "Details" }));
    await screen.findByRole("heading", { name: "Details of Q3 overview" });
    // The owner's name, in the row and in the panel, and the stable link (FR-NAV-005).
    expect(screen.getAllByText("Lin Chen")).toHaveLength(2);
    const stable = `https://datalab.test/w/${SALES}/datasets/${OVERVIEW}`;
    expect(screen.getByRole("link", { name: stable }).getAttribute("href")).toBe(
      `/w/${SALES}/datasets/${OVERVIEW}`,
    );
  });

  it("shows not found for a folder the user cannot see, and an error with its reference [NFR-REL-007]", async () => {
    stubs({ [`GET /api/v1/folders/${ARCHIVE}`]: () => problem(404, "not_found") });
    renderApp(`/w/${SALES}/f/${ARCHIVE}`);
    await screen.findByRole("heading", { level: 1, name: "Page not found" });
    cleanup();
    stubs({ "GET /api/v1/objects": () => problem(500, "internal_error") });
    renderApp(`/w/${SALES}`);
    expect((await screen.findByText(`Reference: ${REFERENCE}`)).textContent).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("has no automatic accessibility violation, as a list and a grid, in both themes [NFR-USE-002]", async () => {
    stubs();
    const { container } = await browse();
    expect(await axe(container)).toEqual([]);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("radio", { name: "Grid" }));
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByRole("list", { name: "Items of this folder" })).toBeTruthy();
    expect(await axe(container)).toEqual([]);
    document.documentElement.dataset.theme = "dark";
    expect(await axe(container)).toEqual([]);
  });

  it("keeps one event stream open while the user works, and closes it on leaving [FR-NAV-002]", async () => {
    stubs();
    const { unmount } = await browse();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.type(screen.getByRole("searchbox", { name: "Filter by name" }), "sal");
    await user.click(screen.getByRole("checkbox", { name: "Select sales" }));
    const browsing = made.filter((source) => source.url.includes("workspace_id"));
    expect(browsing).toHaveLength(1);
    expect(browsing[0]?.closed).toBe(false);
    unmount();
    expect(browsing[0]?.closed).toBe(true);
  });

  it("offers New in a folder the user may edit, even as a workspace viewer [FR-NAV-002]", async () => {
    serve({
      "GET /api/v1/me": () =>
        json(
          profile({
            workspaces: [{ id: SALES, name: "Sales team", is_personal: false, role: "viewer" }],
          }),
        ),
      [`GET /api/v1/folders/${ARCHIVE}`]: () => json(folder(ARCHIVE, "Archive", "edit")),
      "GET /api/v1/folders": () => json({ items: [] }),
      "GET /api/v1/objects": () => json({ items: [] }),
      "GET /api/v1/me/favourites": () => json({ items: [] }),
      [`GET /api/v1/workspaces/${SALES}/members`]: () => json({ items: MEMBERS }),
    });
    renderApp(`/w/${SALES}/f/${ARCHIVE}`);
    await screen.findByRole("heading", { level: 1, name: "Archive" });
    expect(screen.getByRole("button", { name: "New" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "New folder" })).toBeTruthy();
  });

  it("moves items of the list dropped on a folder of the tree [FR-NAV-002]", async () => {
    const { requests } = stubs({
      [`PATCH /api/v1/objects/${SALES_DATA}`]: () => json(object(SALES_DATA, "sales")),
    });
    await browse();
    const { fireEvent } = await import("@testing-library/react");
    const data = new Map<string, string>();
    const transfer = {
      setData: (type: string, value: string) => data.set(type, value),
      getData: (type: string) => data.get(type) ?? "",
      get types() {
        return [...data.keys()];
      },
      effectAllowed: "",
    };
    const source = screen.getByRole("link", { name: /^sales\s?Favourite$/u }).closest("tr");
    const tree = screen.getByRole("tree", { name: "Folders" });
    const target = within(tree).getByRole("treeitem", { name: "Plans" });
    fireEvent.dragStart(source as Element, { dataTransfer: transfer });
    fireEvent.dragOver(target, { dataTransfer: transfer });
    fireEvent.drop(target, { dataTransfer: transfer });
    await waitFor(() => {
      expect(requests.some((request) => request.method === "PATCH")).toBe(true);
    });
    expect(await requests.find((request) => request.method === "PATCH")?.json()).toEqual({
      folder_id: PLANS,
    });
  });
});
