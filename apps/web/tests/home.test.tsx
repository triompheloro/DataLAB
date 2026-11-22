// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// SCR-SHELL-02, the home page (WP-M1-29) against a stub API.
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

function object(n: number, change: Record<string, unknown> = {}) {
  const id = `00000000-0000-4000-8000-0000000d${String(n).padStart(4, "0")}`;
  return {
    id,
    name: `Document ${String(n)}`,
    type: "dataset",
    workspace_id: SALES,
    folder_id: null,
    description: "",
    tags: [],
    owner_id: AMINA,
    created_at: "2026-11-01T09:00:00Z",
    // Two hours before the test's clock, whatever the time zone.
    updated_at: new Date(Date.now() - 2 * 3600 * 1000).toISOString(),
    link: `/w/${SALES}/datasets/${id}`,
    etag: 'W/"1"',
    my_permission: "view",
    my_capabilities: [],
    ...change,
  };
}

function stubs(recent: unknown[], favourites: unknown[]) {
  return serve({
    "GET /api/v1/me": () => json(profile()),
    "GET /api/v1/me/recent": () => json({ items: recent }),
    "GET /api/v1/me/favourites": () => json({ items: favourites }),
  });
}

/** 09:00 local time on 22 November 2026. */
function at(hour: number): void {
  vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date(2026, 10, 22, hour, 0) });
}

beforeEach(() => {
  setUp();
  at(9);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("home", () => {
  it("greets the user and shows the last 8 documents opened, with type, workspace and time [FR-NAV-001]", async () => {
    const recent = Array.from({ length: 10 }, (_, n) => object(n + 1));
    const overview = object(2, { type: "dashboard", workspace_id: PERSONAL, name: "Q3 overview" });
    recent.splice(1, 1, overview);
    stubs(recent, []);
    renderApp("/");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Good morning, Amina Moreau" }),
    ).toBeTruthy();
    const section = screen.getByRole("region", { name: "Recent" });
    const cards = within(section).getAllByRole("listitem");
    expect(cards).toHaveLength(8);
    expect(cards.at(0)?.textContent).toContain("Document 1");
    expect(cards.at(0)?.textContent).toContain("Dataset");
    expect(cards.at(0)?.textContent).toContain("Sales team · updated 2 hr. ago");
    expect(cards.at(1)?.textContent).toContain("Dashboard");
    expect(cards.at(1)?.textContent).toContain("Amina Moreau");
    expect(within(section).getByRole("link", { name: "Q3 overview" }).getAttribute("href")).toBe(
      overview.link,
    );
    expect(screen.queryByText("Document 9")).toBeNull();
  });

  it("says good afternoon and good evening by the hour, in French too [FR-NAV-001]", async () => {
    at(15);
    stubs([object(1)], []);
    const first = renderApp("/");
    expect(
      await screen.findByRole("heading", { name: "Good afternoon, Amina Moreau" }),
    ).toBeTruthy();
    first.unmount();
    at(20);
    serve({
      "GET /api/v1/me": () => json(profile({ preferences: { language: "fr" } })),
      "GET /api/v1/me/recent": () => json({ items: [object(1)] }),
      "GET /api/v1/me/favourites": () => json({ items: [] }),
    });
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Bonsoir, Amina Moreau" })).toBeTruthy();
    expect(screen.getByRole("region", { name: "Récents" })).toBeTruthy();
  });

  it("lists the favourites, and says that nothing needs attention [FR-NAV-001]", async () => {
    stubs([], [object(1, { name: "Sales model", type: "data_model" })]);
    renderApp("/");
    const favourites = await screen.findByRole("region", { name: "Favourites" });
    expect(within(favourites).getByRole("link", { name: "Sales model" })).toBeTruthy();
    expect(within(favourites).getByText("Data model")).toBeTruthy();
    expect(screen.getByRole("region", { name: "Recent" }).textContent).toContain(
      "Documents you open appear here.",
    );
    expect(screen.getByRole("region", { name: "Needs attention" }).textContent).toContain(
      "Nothing needs your attention.",
    );
  });

  it("welcomes a new user without the first-use cards whose screens do not exist yet [FR-NAV-001]", async () => {
    stubs([], []);
    renderApp("/");
    const welcome = await screen.findByRole("region", { name: "Welcome to DataLab" });
    expect(welcome.textContent).toContain("will appear here");
    expect(screen.queryByRole("region", { name: "Recent" })).toBeNull();
    for (const card of ["Upload a file", "Connect a database", "Explore the sample workspace"]) {
      expect(screen.queryByText(card)).toBeNull();
    }
  });

  it("shows the loading state while the documents are read [FR-NAV-001]", async () => {
    serve({
      "GET /api/v1/me": () => json(profile()),
      "GET /api/v1/me/recent": () => new Promise<Response>(() => undefined),
      "GET /api/v1/me/favourites": () => json({ items: [] }),
    });
    renderApp("/");
    expect(await screen.findByLabelText("Loading…")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Recent" })).toBeNull();
  });

  it("says why the home page could not load, with its reference, and tries again [FR-NAV-001]", async () => {
    let fail = true;
    serve({
      "GET /api/v1/me": () => json(profile()),
      "GET /api/v1/me/recent": () =>
        fail ? problem(500, "internal_error") : json({ items: [object(1)] }),
      "GET /api/v1/me/favourites": () => json({ items: [] }),
    });
    renderApp("/");
    expect(await screen.findByText(`Reference: ${REFERENCE}`)).toBeTruthy();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Document 1" })).toBeTruthy();
  });

  it("opens a document from the keyboard [FR-NAV-001]", async () => {
    stubs([object(1)], []);
    const { router } = renderApp("/");
    const link = await screen.findByRole("link", { name: "Document 1" });
    link.focus();
    await userEvent.keyboard("{Enter}");
    await waitFor(() => {
      expect(router.state.location.pathname).toBe(object(1).link);
    });
  });

  it("has no automatic accessibility violation, filled and empty, in both themes [NFR-USE-002]", async () => {
    stubs([object(1)], [object(2)]);
    const { container, unmount } = renderApp("/");
    await screen.findByRole("region", { name: "Favourites" });
    expect(await axe(container)).toEqual([]);
    document.documentElement.dataset.theme = "dark";
    expect(await axe(container)).toEqual([]);
    unmount();
    delete document.documentElement.dataset.theme;
    stubs([], []);
    const empty = renderApp("/");
    await screen.findByRole("region", { name: "Welcome to DataLab" });
    expect(await axe(empty.container)).toEqual([]);
  });
});
