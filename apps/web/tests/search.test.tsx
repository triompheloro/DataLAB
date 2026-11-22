// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// SCR-SHELL-04, search (WP-M1-29): the palette and the full results page, against a stub API.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "./axe.js";
import {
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

const AMINA = "00000000-0000-4000-8000-0000000000aa";
const LIN = "00000000-0000-4000-8000-0000000000bb";
const REPORTS = "00000000-0000-4000-8000-00000000f001";

let next = 0;
function object(name: string, change: Record<string, unknown> = {}) {
  next += 1;
  const id = `00000000-0000-4000-8000-0000000d${String(next).padStart(4, "0")}`;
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
    etag: 'W/"1"',
    my_permission: "view",
    my_capabilities: [],
    ...change,
  };
}

const MEMBERS = [
  { principal_id: AMINA, principal_type: "user", name: "Amina Moreau", role: "editor" },
  { principal_id: LIN, principal_type: "user", name: "Lin Chen", role: "editor" },
];

/** The shell at `path`, with `search` answering `GET /search`. */
function stubs(
  search: (request: Request) => Response | Promise<Response>,
  change: Record<string, (request: Request) => Response | Promise<Response>> = {},
) {
  return serve({
    "GET /api/v1/me": () => json(profile()),
    "GET /api/v1/me/recent": () => json({ items: [] }),
    "GET /api/v1/me/favourites": () => json({ items: [] }),
    "GET /api/v1/search": search,
    [`GET /api/v1/folders/${REPORTS}`]: () =>
      json({
        id: REPORTS,
        name: "Reports",
        workspace_id: SALES,
        parent_id: null,
        link: `/w/${SALES}/f/${REPORTS}`,
        etag: 'W/"1"',
        my_permission: "view",
      }),
    [`GET /api/v1/workspaces/${SALES}/members`]: () => json({ items: MEMBERS }),
    [`GET /api/v1/workspaces/${PERSONAL}/members`]: () => json({ items: [MEMBERS[0]] }),
    ...change,
  });
}

async function openPalette() {
  await screen.findByRole("button", { name: "Amina Moreau" });
  await userEvent.keyboard("{Control>}k{/Control}");
  return screen.getByRole("dialog", { name: "Search" });
}

beforeEach(() => {
  setUp();
  vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date("2026-11-21T12:00:00Z") });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("search palette", () => {
  it("groups the best matches by type, 5 per group, with their workspace and folder [FR-NAV-003]", async () => {
    const datasets = Array.from({ length: 7 }, (_, n) => object(`sales ${String(n + 1)}`));
    const answer = [
      ...datasets,
      object("Sales overview", { type: "dashboard", folder_id: REPORTS }),
    ];
    const stub = stubs(() => json({ items: answer }));
    renderApp("/");
    const palette = await openPalette();
    await userEvent.keyboard("sales");
    const groups = await within(palette).findAllByRole("group");
    expect(groups.map((group) => group.getAttribute("aria-labelledby") !== null)).toEqual([
      true,
      true,
    ]);
    const [first, second] = groups;
    expect(within(first as HTMLElement).getAllByRole("option")).toHaveLength(5);
    expect(first?.textContent).toContain("Dataset");
    expect(second?.textContent).toContain("Dashboard");
    await waitFor(() => {
      expect(within(second as HTMLElement).getByRole("option").textContent).toContain(
        "Sales overview",
      );
      expect(within(second as HTMLElement).getByRole("option").textContent).toContain(
        "Sales team › Reports",
      );
    });
    const asked = stub.requests.find((request) => request.url.includes("/api/v1/search"));
    expect(new URL(asked?.url ?? "").searchParams.get("q")).toBe("sales");
  });

  it("opens the match chosen with the arrows and Enter, and closes on Escape [FR-NAV-003]", async () => {
    const found = object("sales");
    stubs(() => json({ items: [found] }));
    const { router } = renderApp("/");
    let palette = await openPalette();
    await userEvent.keyboard("sales");
    await within(palette).findByRole("option", { name: /sales/u });
    await userEvent.keyboard("{ArrowDown}");
    const field = within(palette).getByRole("combobox");
    const option = within(palette).getByRole("option", { name: /sales/u });
    expect(field.getAttribute("aria-activedescendant")).toBe(option.id);
    expect(option.getAttribute("aria-selected")).toBe("true");
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe(found.link);
    expect(screen.queryByRole("dialog")).toBeNull();

    palette = await openPalette();
    expect(palette).toBeTruthy();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens the full results page on Enter in the query [FR-NAV-003]", async () => {
    stubs(() => json({ items: [object("sales")] }));
    const { router } = renderApp("/");
    await openPalette();
    await userEvent.keyboard("sales q3{Enter}");
    expect(router.state.location.pathname).toBe("/search");
    expect(router.state.location.search).toBe("?q=sales+q3");
    expect(await screen.findByRole("heading", { level: 1, name: "Search" })).toBeTruthy();
  });

  it("says that nothing matches, in the specified words [FR-NAV-003]", async () => {
    stubs(() => json({ items: [] }));
    renderApp("/");
    const palette = await openPalette();
    await userEvent.keyboard("xyz");
    expect(
      await within(palette).findByText("Nothing matches 'xyz' in what you can access."),
    ).toBeTruthy();
    expect(within(palette).queryAllByRole("option")).toHaveLength(0);
  });

  it("offers the commands of the current screen, and runs the one chosen [FR-NAV-003]", async () => {
    const browser = {
      "GET /api/v1/folders": () => json({ items: [] }),
      "GET /api/v1/objects": () => json({ items: [] }),
    };
    stubs(() => json({ items: [] }), browser);
    renderApp(`/w/${SALES}`);
    await screen.findByRole("heading", { level: 1, name: "Sales team" });
    const palette = await openPalette();
    const command = within(palette).getByRole("option", { name: "New folder" });
    expect(within(palette).getByRole("group", { name: "Commands" })).toBeTruthy();
    await userEvent.click(command);
    expect(await screen.findByRole("dialog", { name: "New folder" })).toBeTruthy();
  });

  it("offers no command the user may not run there [FR-NAV-003]", async () => {
    stubs(() => json({ items: [] }), {
      "GET /api/v1/me": () =>
        json(
          profile({
            workspaces: [{ id: SALES, name: "Sales team", is_personal: false, role: "viewer" }],
          }),
        ),
      "GET /api/v1/folders": () => json({ items: [] }),
      "GET /api/v1/objects": () => json({ items: [] }),
    });
    renderApp(`/w/${SALES}`);
    await screen.findByRole("heading", { level: 1, name: "Sales team" });
    const palette = await openPalette();
    expect(within(palette).queryByRole("option", { name: "New folder" })).toBeNull();
  });

  it("says it is searching while the answer has not come [FR-NAV-003]", async () => {
    stubs(() => new Promise<Response>(() => undefined));
    renderApp("/");
    const palette = await openPalette();
    await userEvent.keyboard("sales");
    expect(await within(palette).findByLabelText("Searching…")).toBeTruthy();
    expect(within(palette).queryAllByRole("option")).toHaveLength(0);
  });

  it("has no automatic accessibility violation, in both themes [NFR-USE-002]", async () => {
    stubs(() =>
      json({ items: [object("sales"), object("Sales overview", { type: "dashboard" })] }),
    );
    renderApp("/");
    const palette = await openPalette();
    await userEvent.keyboard("sales{ArrowDown}");
    await within(palette).findAllByRole("option");
    expect(await axe(document.body)).toEqual([]);
    document.documentElement.dataset.theme = "dark";
    expect(await axe(document.body)).toEqual([]);
  });
});

describe("search results", () => {
  it("lists every match over all pages, with type, place, owner and time [FR-NAV-003]", async () => {
    const first = object("sales", { description: "Orders of 2026", folder_id: REPORTS });
    const second = object("sales by region", { owner_id: LIN, type: "sheet" });
    stubs((request) =>
      new URL(request.url).searchParams.get("cursor") === null
        ? json({ items: [first], next_cursor: "c2" })
        : json({ items: [second] }),
    );
    renderApp("/search?q=sales");
    const list = await screen.findByRole("list", { name: "Results" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(within(list).getByRole("link", { name: "sales" }).getAttribute("href")).toBe(first.link);
    expect(items.at(0)?.textContent).toContain("Orders of 2026");
    await waitFor(() => {
      expect(items.at(0)?.textContent).toContain("Dataset · Sales team › Reports · Amina Moreau");
      expect(items.at(1)?.textContent).toContain("Sheet · Sales team · Lin Chen · updated");
    });
    expect(screen.getByRole("status").textContent).toBe("2 results");
  });

  it("shows only what the server answered: never an object the user may not view [FR-NAV-003]", async () => {
    const visible = object("sales");
    // Known to the page from elsewhere, but not in the search answer.
    const elsewhere = object("sales secret");
    stubs(() => json({ items: [visible] }), {
      "GET /api/v1/me/recent": () => json({ items: [elsewhere] }),
    });
    const { router } = renderApp("/");
    await screen.findByRole("link", { name: "sales secret" });
    await router.navigate("/search?q=sales");
    const list = await screen.findByRole("list", { name: "Results" });
    expect(
      within(list)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["sales"]);
  });

  it("shows the loading state while the matches are read [FR-NAV-003]", async () => {
    stubs(() => new Promise<Response>(() => undefined));
    renderApp("/search?q=sales");
    expect(await screen.findByLabelText("Loading…")).toBeTruthy();
    expect(screen.queryByRole("list", { name: "Results" })).toBeNull();
  });

  it("starts a new search without the previous query's text or filters [FR-NAV-003]", async () => {
    stubs((request) =>
      json({
        items:
          new URL(request.url).searchParams.get("q") === "sales"
            ? [object("sales")]
            : [object("orders")],
      }),
    );
    const { router } = renderApp("/search?q=sales");
    await screen.findByRole("link", { name: "sales" });
    await userEvent.click(screen.getByRole("combobox", { name: "Type" }));
    await userEvent.click(screen.getByRole("option", { name: "Notebook" }));
    expect(screen.getByText("No result matches these filters.")).toBeTruthy();
    await openPalette();
    await userEvent.keyboard("orders{Enter}");
    expect(router.state.location.search).toBe("?q=orders");
    expect(await screen.findByRole("link", { name: "orders" })).toBeTruthy();
    expect(screen.getByRole<HTMLInputElement>("searchbox", { name: "Search for" }).value).toBe(
      "orders",
    );
    expect(screen.getByRole("combobox", { name: "Type" }).textContent).toContain("All");
  });

  it("filters by type, owner and tag, and asks the server for one workspace [FR-NAV-003]", async () => {
    const answer = [
      object("sales", { tags: ["q3"] }),
      object("sales model", { type: "data_model", owner_id: LIN }),
      object("Sales notebook", { type: "notebook", workspace_id: PERSONAL }),
    ];
    const stub = stubs((request) => {
      const workspace = new URL(request.url).searchParams.get("workspace_id");
      return json({
        items: workspace === null ? answer : answer.filter((o) => o.workspace_id === workspace),
      });
    });
    const { router } = renderApp("/search?q=sales");
    const list = await screen.findByRole("list", { name: "Results" });
    const names = () =>
      within(screen.getByRole("list", { name: "Results" }))
        .getAllByRole("link")
        .map((link) => link.textContent);
    expect(within(list).getAllByRole("listitem")).toHaveLength(3);

    await userEvent.click(screen.getByRole("combobox", { name: "Type" }));
    await userEvent.click(screen.getByRole("option", { name: "Data model" }));
    expect(names()).toEqual(["sales model"]);
    await userEvent.click(screen.getByRole("combobox", { name: "Type" }));
    await userEvent.click(screen.getByRole("option", { name: "All" }));

    await waitFor(async () => {
      await userEvent.click(screen.getByRole("combobox", { name: "Owner" }));
      expect(screen.getByRole("option", { name: "Lin Chen" })).toBeTruthy();
    });
    await userEvent.click(screen.getByRole("option", { name: "Lin Chen" }));
    expect(names()).toEqual(["sales model"]);
    await userEvent.click(screen.getByRole("combobox", { name: "Owner" }));
    await userEvent.click(screen.getByRole("option", { name: "Anyone" }));

    await userEvent.click(screen.getByRole("combobox", { name: "Tag" }));
    await userEvent.click(screen.getByRole("option", { name: "q3" }));
    expect(names()).toEqual(["sales"]);
    await userEvent.click(screen.getByRole("combobox", { name: "Tag" }));
    await userEvent.click(screen.getByRole("option", { name: "Any" }));

    await userEvent.click(screen.getByRole("combobox", { name: "Workspace" }));
    await userEvent.click(screen.getByRole("option", { name: "Amina Moreau" }));
    await waitFor(() => {
      expect(names()).toEqual(["Sales notebook"]);
    });
    expect(router.state.location.search).toBe(`?q=sales&workspace=${PERSONAL}`);
    const asked = stub.requests.filter((request) => request.url.includes("/api/v1/search"));
    expect(new URL(asked.at(-1)?.url ?? "").searchParams.get("workspace_id")).toBe(PERSONAL);
  });

  it("says when no result matches the filters, and clears them [FR-NAV-003]", async () => {
    stubs(() => json({ items: [object("sales")] }));
    renderApp("/search?q=sales");
    await screen.findByRole("list", { name: "Results" });
    await userEvent.click(screen.getByRole("combobox", { name: "Type" }));
    await userEvent.click(screen.getByRole("option", { name: "Notebook" }));
    expect(screen.getByText("No result matches these filters.")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await screen.findByRole("link", { name: "sales" })).toBeTruthy();
  });

  it("says that nothing matches, in the specified words, and searches again [FR-NAV-003]", async () => {
    stubs((request) =>
      json({
        items: new URL(request.url).searchParams.get("q") === "sales" ? [object("sales")] : [],
      }),
    );
    const { router } = renderApp("/search?q=xyz");
    expect(await screen.findByText("Nothing matches 'xyz' in what you can access.")).toBeTruthy();
    const field = screen.getByRole("searchbox", { name: "Search for" });
    await userEvent.clear(field);
    await userEvent.type(field, "sales{Enter}");
    expect(router.state.location.search).toBe("?q=sales");
    expect(await screen.findByRole("link", { name: "sales" })).toBeTruthy();
  });

  it("asks what to look for without a query, and says why a search failed, with its reference [FR-NAV-003]", async () => {
    let fail = true;
    stubs(() => (fail ? problem(500, "internal_error") : json({ items: [object("sales")] })));
    const first = renderApp("/search");
    expect(await screen.findByText(/Type what you are looking for/u)).toBeTruthy();
    first.unmount();
    renderApp("/search?q=sales");
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "sales" })).toBeTruthy();
  });

  it("has no automatic accessibility violation, with results and without, in both themes [NFR-USE-002]", async () => {
    stubs((request) =>
      json({
        items: new URL(request.url).searchParams.get("q") === "sales" ? [object("sales")] : [],
      }),
    );
    const { container, unmount } = renderApp("/search?q=sales");
    await screen.findByRole("list", { name: "Results" });
    expect(await axe(container)).toEqual([]);
    document.documentElement.dataset.theme = "dark";
    expect(await axe(container)).toEqual([]);
    unmount();
    const empty = renderApp("/search?q=xyz");
    await screen.findByText("Nothing matches 'xyz' in what you can access.");
    expect(await axe(empty.container)).toEqual([]);
  });
});
