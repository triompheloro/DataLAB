// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// SCR-ADM-01's recycle bin tab, the browser's ⚙ button (SCR-SHELL-03) and the creation of a
// workspace (WP-M1-31), against a stub API.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "./axe.js";
import {
  type Handler,
  json,
  PERSONAL,
  problem,
  profile,
  REFERENCE,
  renderApp,
  SALES,
  serve,
  setUp,
} from "./harness.js";

const NOW = new Date("2026-11-22T12:00:00Z");
const REPORT = "00000000-0000-4000-8000-0000000009b1";
const OLD = "00000000-0000-4000-8000-0000000009b2";
const CREATED = "00000000-0000-4000-8000-0000000009c1";
const ADMIN = profile({
  workspaces: [
    { id: PERSONAL, name: "Amina Moreau", is_personal: true, role: "administrator" },
    { id: SALES, name: "Sales team", is_personal: false, role: "administrator" },
  ],
});
const BIN = `/api/v1/workspaces/${SALES}/recycle-bin`;

function item(id: string, name: string, deleted: string, purge: string) {
  return {
    id,
    type: "dataset",
    name,
    folder_id: null,
    owner_id: "00000000-0000-4000-8000-0000000000aa",
    deleted_at: deleted,
    purge_at: purge,
  };
}

const ITEMS = [
  item(OLD, "old orders", "2026-10-23T18:00:00Z", "2026-11-22T18:00:00Z"),
  item(REPORT, "quarterly", "2026-11-21T12:00:00Z", "2026-12-21T12:00:00Z"),
];

function stubs(change: Record<string, Handler> = {}, me = ADMIN) {
  let binned = [...ITEMS];
  return serve({
    "GET /api/v1/me": () => json(me),
    [`GET ${BIN}`]: () => json({ items: binned }),
    [`POST /api/v1/objects/${REPORT}/restore`]: () => {
      binned = binned.filter((found) => found.id !== REPORT);
      return json(ITEMS[1]);
    },
    [`DELETE /api/v1/objects/${OLD}/purge`]: () => {
      binned = binned.filter((found) => found.id !== OLD);
      return new Response(null, { status: 204 });
    },
    "GET /api/v1/folders": () => json({ items: [] }),
    "GET /api/v1/objects": () => json({ items: [] }),
    "GET /api/v1/me/favourites": () => json({ items: [] }),
    [`GET /api/v1/workspaces/${SALES}/members`]: () => json({ items: [] }),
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
  vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("workspace settings", () => {
  it("opens from the browser's ⚙, for workspace administrators only [FR-VER-004]", async () => {
    stubs();
    const { router, unmount } = renderApp(`/w/${SALES}`);
    await userEvent.click(await screen.findByRole("button", { name: "Workspace settings" }));
    expect(router.state.location.pathname).toBe(`/w/${SALES}/settings/members`);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Sales team · Settings" }),
    ).toBeTruthy();
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
      "Members",
      "Recycle bin",
    ]);
    unmount();

    stubs({}, profile());
    renderApp(`/w/${SALES}`);
    await screen.findByText("This folder is empty. Create something here.");
    expect(screen.queryByRole("button", { name: "Workspace settings" })).toBeNull();
  });

  it("shows not found for a section that is not built yet [FR-VER-004]", async () => {
    stubs();
    renderApp(`/w/${SALES}/settings/permissions`);
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeTruthy();
  });
});

describe("recycle bin", () => {
  it("lists the deleted items, the last deleted first, with their date and days left [FR-VER-004]", async () => {
    stubs();
    renderApp(`/w/${SALES}/settings/bin`);
    const table = await screen.findByRole("table", { name: "Deleted items" });
    const rows = within(table)
      .getAllByRole("row")
      .slice(1)
      .map((row) =>
        within(row)
          .getAllByRole("cell")
          .slice(0, 3)
          .map((cell) => cell.textContent),
      );
    expect(rows.map((row) => [row[0], row[2]])).toEqual([
      ["quarterly", "29 days"],
      ["old orders", "1 day"],
    ]);
    expect(rows[0]?.[1]).toContain("2026");
    expect(
      screen.getByText(
        "Deleted items stay here until their time runs out, then they are deleted for good.",
      ),
    ).toBeTruthy();
  });

  it("restores an item, says so and lists the bin again [FR-VER-004]", async () => {
    const { requests } = stubs();
    renderApp(`/w/${SALES}/settings/bin`);
    await userEvent.click(await screen.findByRole("button", { name: "Restore quarterly" }));
    expect(await screen.findByText("quarterly is restored.")).toBeTruthy();
    expect(sent(requests, "POST", `/api/v1/objects/${REPORT}/restore`)).toHaveLength(1);
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Restore quarterly" })).toBeNull();
    });
    expect(screen.getByRole("button", { name: "Restore old orders" })).toBeTruthy();
  });

  it("is read again after a deletion in the browser [FR-VER-004]", async () => {
    const DATA = "00000000-0000-4000-8000-0000000009d1";
    const { requests } = stubs({
      "GET /api/v1/objects": () =>
        json({
          items: [
            {
              id: DATA,
              name: "orders",
              type: "dataset",
              workspace_id: SALES,
              folder_id: null,
              description: "",
              tags: [],
              owner_id: "00000000-0000-4000-8000-0000000000aa",
              created_at: "2026-11-01T09:00:00Z",
              updated_at: "2026-11-21T10:00:00Z",
              link: `/w/${SALES}/datasets/${DATA}`,
              etag: 'W/"3"',
              my_permission: "manage",
              my_capabilities: [],
            },
          ],
        }),
      [`DELETE /api/v1/objects/${DATA}`]: () => new Response(null, { status: 204 }),
    });
    const { router } = renderApp(`/w/${SALES}/settings/bin`);
    await screen.findByRole("table", { name: "Deleted items" });
    expect(sent(requests, "GET", BIN)).toHaveLength(1);
    await router.navigate(`/w/${SALES}`);
    await userEvent.click(await screen.findByRole("button", { name: "Actions for orders" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    expect(await screen.findByText("Moved to the recycle bin.")).toBeTruthy();
    await router.navigate(`/w/${SALES}/settings/bin`);
    await screen.findByRole("table", { name: "Deleted items" });
    await waitFor(() => {
      expect(sent(requests, "GET", BIN)).toHaveLength(2);
    });
  });

  it("deletes an item for good only once confirmed [FR-VER-004]", async () => {
    const { requests } = stubs();
    renderApp(`/w/${SALES}/settings/bin`);
    const open = await screen.findByRole("button", { name: "Delete old orders now" });
    await userEvent.click(open);
    let dialog = screen.getByRole("dialog", { name: "Delete old orders for good?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(sent(requests, "DELETE", `/api/v1/objects/${OLD}/purge`)).toHaveLength(0);

    await userEvent.click(open);
    dialog = screen.getByRole("dialog", { name: "Delete old orders for good?" });
    expect(within(dialog).getByText("It cannot be restored afterwards.")).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete for good" }));
    expect(await screen.findByText("old orders is deleted for good.")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(sent(requests, "DELETE", `/api/v1/objects/${OLD}/purge`)).toHaveLength(1);
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Delete old orders now" })).toBeNull();
    });
  });

  it("shows a refused deletion in its dialog, and a refused restore on the page [FR-VER-004]", async () => {
    stubs({
      [`DELETE /api/v1/objects/${OLD}/purge`]: () => problem(403, "forbidden"),
      [`POST /api/v1/objects/${REPORT}/restore`]: () => problem(403, "forbidden"),
    });
    renderApp(`/w/${SALES}/settings/bin`);
    await userEvent.click(await screen.findByRole("button", { name: "Delete old orders now" }));
    const dialog = screen.getByRole("dialog", { name: "Delete old orders for good?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete for good" }));
    expect(await within(dialog).findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    await userEvent.click(screen.getByRole("button", { name: "Restore quarterly" }));
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    expect(screen.queryByText("quarterly is restored.")).toBeNull();
    expect(screen.getByRole("button", { name: "Restore quarterly" })).toBeTruthy();
  });

  it("says when the bin is empty [FR-VER-004]", async () => {
    stubs({ [`GET ${BIN}`]: () => json({ items: [] }) });
    renderApp(`/w/${SALES}/settings/bin`);
    expect(await screen.findByText("The recycle bin is empty.")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows the loading state, then the error with its reference, and tries again [FR-VER-004]", async () => {
    let fail = true;
    let release = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    stubs({
      [`GET ${BIN}`]: async () => {
        await held;
        return fail ? problem(500, "internal") : json({ items: ITEMS });
      },
    });
    renderApp(`/w/${SALES}/settings/bin`);
    await screen.findByRole("tab", { name: "Recycle bin" });
    await vi.advanceTimersByTimeAsync(300);
    expect(await screen.findByLabelText("Loading…")).toBeTruthy();
    release();
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("table", { name: "Deleted items" })).toBeTruthy();
  });

  it("tells an editor they see what they own, and a viewer they may not open it [FR-VER-004]", async () => {
    const editor = stubs({}, profile());
    const first = renderApp(`/w/${SALES}/settings/bin`);
    expect(
      await screen.findByText(
        "You see the deleted items you own. Deleted items stay here until their time runs out, then they are deleted for good.",
      ),
    ).toBeTruthy();
    expect(await screen.findByRole("table", { name: "Deleted items" })).toBeTruthy();
    expect(sent(editor.requests, "GET", BIN)).toHaveLength(1);
    first.unmount();

    const viewer = stubs(
      {},
      profile({
        workspaces: [{ id: SALES, name: "Sales team", is_personal: false, role: "viewer" }],
      }),
    );
    renderApp(`/w/${SALES}/settings/bin`);
    expect(
      await screen.findByText(
        "Only editors and administrators of this workspace can open its recycle bin.",
      ),
    ).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(sent(viewer.requests, "GET", BIN)).toHaveLength(0);
  });

  it("is used by keyboard alone [FR-VER-004]", async () => {
    const { requests } = stubs();
    renderApp(`/w/${SALES}/settings/bin`);
    const restore = await screen.findByRole("button", { name: "Restore quarterly" });
    restore.focus();
    await userEvent.keyboard("{Tab}");
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Delete quarterly now" }),
    );
    await userEvent.keyboard("{Enter}");
    const dialog = screen.getByRole("dialog", { name: "Delete quarterly for good?" });
    await waitFor(() => {
      expect(dialog.contains(document.activeElement)).toBe(true);
    });
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => {
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: "Delete quarterly now" }),
      );
    });
    await userEvent.keyboard("{Shift>}{Tab}{/Shift}{Enter}");
    expect(await screen.findByText("quarterly is restored.")).toBeTruthy();
    expect(sent(requests, "POST", `/api/v1/objects/${REPORT}/restore`)).toHaveLength(1);
  });
});

describe("new workspace", () => {
  it("is offered to those the platform setting lets create one [FR-WS-022]", async () => {
    stubs({ "GET /api/v1/me/recent": () => json({ items: [] }) }, profile());
    const first = renderApp(`/w/${SALES}`);
    await screen.findByText("This folder is empty. Create something here.");
    expect(screen.queryByRole("button", { name: "New workspace" })).toBeNull();
    first.unmount();
    // A platform administrator the setting does not let create one sees no entry either.
    stubs({}, profile({ is_platform_admin: true, may_create_workspaces: false }));
    const second = renderApp(`/w/${SALES}`);
    await screen.findByText("This folder is empty. Create something here.");
    expect(screen.queryByRole("button", { name: "New workspace" })).toBeNull();
    second.unmount();
    stubs({}, profile({ may_create_workspaces: true }));
    renderApp(`/w/${SALES}`);
    expect(await screen.findByRole("button", { name: "New workspace" })).toBeTruthy();
  });

  it("asks for a name, creates the workspace and opens it [FR-WS-022]", async () => {
    let me = profile({ may_create_workspaces: true });
    const { requests } = stubs(
      {
        "GET /api/v1/me": () => json(me),
        "POST /api/v1/workspaces": () => {
          me = {
            ...me,
            workspaces: [
              ...me.workspaces,
              { id: CREATED, name: "Finance", is_personal: false, role: "administrator" },
            ],
          };
          return json(
            {
              id: CREATED,
              name: "Finance",
              description: "Budgets",
              is_personal: false,
              my_role: "administrator",
              etag: '"1"',
            },
            201,
          );
        },
      },
      me,
    );
    const { router } = renderApp(`/w/${SALES}`);
    await userEvent.click(await screen.findByRole("button", { name: "New workspace" }));
    const dialog = screen.getByRole("dialog", { name: "New workspace" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(within(dialog).getByText("Enter a name.")).toBeTruthy();
    expect(sent(requests, "POST", "/api/v1/workspaces")).toHaveLength(0);
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), " Finance ");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Description" }), "Budgets");
    // Enter submits too, through the form's submit button: checked in a browser (tests/e2e).
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe(`/w/${CREATED}`);
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    const posted = sent(requests, "POST", "/api/v1/workspaces");
    expect(posted).toHaveLength(1);
    expect(await posted[0]?.json()).toEqual({ name: "Finance", description: "Budgets" });
    expect(await screen.findByRole("heading", { level: 1, name: "Finance" })).toBeTruthy();
    const side = screen.getByRole("navigation", { name: "Main navigation" });
    expect(within(side).getByRole("link", { name: "Finance" })).toBeTruthy();
  });

  it("keeps the dialog open with the server's refusal [FR-WS-022]", async () => {
    stubs(
      { "POST /api/v1/workspaces": () => problem(403, "forbidden") },
      profile({ may_create_workspaces: true }),
    );
    const { router } = renderApp(`/w/${SALES}`);
    await userEvent.click(await screen.findByRole("button", { name: "New workspace" }));
    const dialog = screen.getByRole("dialog", { name: "New workspace" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "Finance");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await within(dialog).findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    expect(router.state.location.pathname).toBe(`/w/${SALES}`);
  });
});

describe("accessibility", () => {
  it("has no automatic accessibility violation, in both themes [NFR-USE-002] [FR-VER-004]", async () => {
    stubs({}, { ...ADMIN, may_create_workspaces: true });
    const { container } = renderApp(`/w/${SALES}/settings/bin`);
    await screen.findByRole("table", { name: "Deleted items" });
    const check = async () => {
      delete document.documentElement.dataset.theme;
      expect(await axe(container)).toEqual([]);
      document.documentElement.dataset.theme = "dark";
      expect(await axe(container)).toEqual([]);
    };
    await check();
    await userEvent.click(screen.getByRole("button", { name: "Delete old orders now" }));
    await check();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "New workspace" }));
    await check();
  });
});
