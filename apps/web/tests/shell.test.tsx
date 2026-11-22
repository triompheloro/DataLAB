// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { goTo } from "../src/data/session.js";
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
  viewport,
} from "./harness.js";

vi.mock("../src/data/session.js", async (original) => ({
  ...(await original<typeof import("../src/data/session.js")>()),
  goTo: vi.fn(),
}));

beforeEach(setUp);
afterEach(() => {
  cleanup();
  vi.mocked(goTo).mockClear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** The shell signed in as `who`, at `path`. */
async function signedIn(path = "/", who = profile()) {
  const stub = serve({
    "GET /api/v1/me": () => json(who),
    "GET /api/v1/me/recent": () => json({ items: [] }),
    "GET /api/v1/me/favourites": () => json({ items: [] }),
  });
  const view = renderApp(path);
  await screen.findByRole("button", { name: who.display_name });
  return { ...view, stub };
}

describe("session", () => {
  it("sends a visitor without a session to sign-in, to come back to the address asked for [FR-NAV-005]", async () => {
    serve({ "GET /api/v1/me": () => problem(401, "not_authenticated") });
    renderApp(`/w/${SALES}/datasets/d1/columns?sort=name`);
    await waitFor(() => {
      expect(goTo).toHaveBeenCalledWith(
        `/api/v1/auth/start?return_to=${encodeURIComponent(`/w/${SALES}/datasets/d1/columns?sort=name`)}`,
      );
    });
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("shows a notice when the session ends, and signs in again to the same page [NFR-REL-007]", async () => {
    const { stub, client } = await signedIn(`/w/${SALES}`);
    stub.set("GET /api/v1/me", () => problem(401, "not_authenticated"));
    await act(() => client.refetchQueries());
    const notice = await screen.findByRole("dialog", { name: "Your session has ended" });
    // The shell had loaded: no redirection until the user asks for it.
    expect(goTo).not.toHaveBeenCalled();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeTruthy();
    await userEvent.click(within(notice).getByRole("button", { name: "Sign in again" }));
    expect(goTo).toHaveBeenCalledWith(
      `/api/v1/auth/start?return_to=${encodeURIComponent(`/w/${SALES}`)}`,
    );
  });

  it("signs out through the API, removes the shell, and goes where the identity server ends its session [FR-WS-005] [T-NET-09]", async () => {
    const { stub } = await signedIn();
    const ending = "https://datalab.test/auth/realms/datalab/protocol/openid-connect/logout?x=1";
    stub.set("POST /api/v1/auth/logout", () => json({ location: ending }));
    await userEvent.click(screen.getByRole("button", { name: "Amina Moreau" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
    await screen.findByRole("heading", { level: 1, name: "You are signed out" });
    expect(goTo).toHaveBeenCalledWith(ending);
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.queryByText("Sales team")).toBeNull();
    const logout = stub.requests.find((request) => request.method === "POST");
    expect(logout?.headers.get("X-DL-CSRF")).toBe("forgery-token");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(goTo).toHaveBeenLastCalledWith("/api/v1/auth/start?return_to=%2F");
  });

  it("shows the signed-out page at its address without asking for the profile or any data [FR-WS-005] [NFR-USE-002]", async () => {
    const stub = serve({ "GET /api/v1/me": () => json(profile()) });
    const { container } = renderApp("/signed-out");
    await screen.findByRole("heading", { level: 1, name: "You are signed out" });
    expect(stub.requests).toEqual([]);
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(await axe(container)).toEqual([]);
    document.documentElement.dataset.theme = "dark";
    expect(await axe(container)).toEqual([]);
    // By keyboard: the one action is reached with Tab and taken with Enter.
    await userEvent.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Sign in" }));
    await userEvent.keyboard("{Enter}");
    expect(goTo).toHaveBeenCalledWith("/api/v1/auth/start?return_to=%2F");
    expect(stub.requests).toEqual([]);
  });

  it("says why a sign-out failed, with its reference [NFR-REL-007]", async () => {
    const { stub } = await signedIn();
    stub.set("POST /api/v1/auth/logout", () => problem(500, "internal_error"));
    await userEvent.click(screen.getByRole("button", { name: "Amina Moreau" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Sign-out did not complete.");
    expect(alert.textContent).toContain(`Reference: ${REFERENCE}`);
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeTruthy();
  });
});

describe("layout", () => {
  it("shows Home, Favourites, the workspaces with the personal one last, and Jobs; administration only for administrators", async () => {
    await signedIn();
    const nav = screen.getByRole("navigation", { name: "Main navigation" });
    const names = within(nav)
      .getAllByRole("link")
      .map((link) => link.textContent);
    expect(names).toEqual(["Home", "Favourites", "Sales team", "Personal workspace", "Jobs"]);
    expect(within(nav).getByRole("link", { name: "Sales team" }).getAttribute("href")).toBe(
      `/w/${SALES}`,
    );
    expect(within(nav).getByRole("link", { name: "Home" }).getAttribute("aria-current")).toBe(
      "page",
    );
    cleanup();
    await signedIn("/", profile({ is_platform_admin: true }));
    expect(screen.getByRole("link", { name: "Platform administration" }).getAttribute("href")).toBe(
      "/admin/users",
    );
  });

  it("has no automatic accessibility violation, in either theme [NFR-USE-002] [FR-NAV-007]", async () => {
    const { container } = await signedIn();
    expect(await axe(container)).toEqual([]);
    cleanup();
    const dark = await signedIn("/", profile({ preferences: { theme: "dark" } }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(await axe(dark.container)).toEqual([]);
  });

  it("turns the side bar into a drawer under 768 px, closed by Escape with focus back on its button [FR-NAV-008]", async () => {
    viewport(true);
    await signedIn();
    expect(screen.queryByRole("navigation", { name: "Main navigation" })).toBeNull();
    const open = screen.getByRole("button", { name: "Open navigation" });
    await userEvent.click(open);
    const drawer = screen.getByRole("navigation", { name: "Main navigation" });
    expect(document.activeElement).toBe(within(drawer).getByRole("link", { name: "Home" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("navigation", { name: "Main navigation" })).toBeNull();
    expect(document.activeElement).toBe(open);
  });
});

describe("addresses", () => {
  it.each([
    ["an address outside the scheme", "/nowhere"],
    ["a workspace the user is not a member of", "/w/00000000-0000-4000-8000-0000000000ff"],
    ["an unknown workspace section", `/w/${SALES}/settings/unknown`],
    ["a screen not built yet", `/w/${SALES}/datasets/d1/overview`],
  ])("shows the same not-found page for %s [FR-NAV-005]", async (_case, path) => {
    await signedIn(path);
    expect(screen.getByRole("heading", { level: 1, name: "Page not found" })).toBeTruthy();
    expect(document.title).toBe("Page not found · DataLab");
  });
});

describe("states", () => {
  it("shows an API error's message and reference, which can be copied and retried [NFR-REL-007]", async () => {
    const stub = serve({
      "GET /api/v1/me": () =>
        problem(503, "unavailable", {
          title: "The service is starting",
          detail: "Try again in a minute.",
        }),
    });
    const user = userEvent.setup();
    renderApp("/");
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByRole("heading", { name: "The service is starting" })).toBeTruthy();
    expect(alert.textContent).toContain("Try again in a minute.");
    expect(alert.textContent).toContain(`Reference: ${REFERENCE}`);
    await user.click(within(alert).getByRole("button", { name: "Copy the reference" }));
    expect(await navigator.clipboard.readText()).toBe(REFERENCE);
    expect(within(alert).getByRole("button", { name: "Reference copied" })).toBeTruthy();
    stub.set("GET /api/v1/me", () => json(profile()));
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("navigation", { name: "Main navigation" })).toBeTruthy();
  });

  it("shows the offline banner when nothing answers, and removes it by itself [NFR-REL-007]", async () => {
    // A screen that reads nothing but the profile: the one request is the one that fails.
    const { stub, client } = await signedIn("/jobs");
    stub.fetch.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await act(() => client.refetchQueries());
    expect(screen.getByText(/The server cannot be reached/u)).toBeTruthy();
    window.dispatchEvent(new Event("online"));
    await waitFor(() => {
      expect(screen.queryByText(/The server cannot be reached/u)).toBeNull();
    });
  });

  it("shows nothing for 300 ms, then a skeleton, then progress in words [NFR-USE-007]", async () => {
    vi.useFakeTimers();
    serve({ "GET /api/v1/me": () => new Promise<Response>(() => undefined) });
    renderApp("/");
    expect(document.body.textContent).toBe("");
    await act(() => vi.advanceTimersByTimeAsync(300));
    expect(screen.getByLabelText("Loading…")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(700));
    expect(screen.getByRole("progressbar", { name: "Loading…" })).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(9000));
    expect(screen.getByText("Still loading…")).toBeTruthy();
  });

  it("asks for a recent sign-in when the API needs one, and goes where the API says [NFR-REL-007]", async () => {
    const { stub, client } = await signedIn();
    stub.set("GET /api/v1/me", () => problem(403, "reauthentication_required"));
    stub.set("POST /api/v1/auth/reauthenticate", () =>
      json({ location: "https://datalab.test/realms/x" }),
    );
    await act(() => client.refetchQueries());
    const dialog = await screen.findByRole("dialog", { name: "Confirm it is you" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Sign in again" }));
    await waitFor(() => {
      expect(goTo).toHaveBeenCalledWith("https://datalab.test/realms/x");
    });
    const request = stub.requests.find((found) => found.url.endsWith("/reauthenticate"));
    expect(await request?.json()).toEqual({ return_to: "/" });
  });

  it("says why a re-authentication could not start [NFR-REL-007]", async () => {
    const { stub, client } = await signedIn();
    stub.set("GET /api/v1/me", () => problem(403, "reauthentication_required"));
    stub.set("POST /api/v1/auth/reauthenticate", () => problem(503, "unavailable"));
    await act(() => client.refetchQueries());
    const dialog = await screen.findByRole("dialog", { name: "Confirm it is you" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Sign in again" }));
    const alert = await within(dialog).findByRole("alert");
    expect(alert.textContent).toContain("The sign-in could not start.");
    expect(alert.textContent).toContain(`Reference: ${REFERENCE}`);
    expect(goTo).not.toHaveBeenCalled();
  });
});

describe("language, regional format and theme", () => {
  it("switches every visible text to French at once, and saves it to the profile [FR-NAV-006] [NFR-USE-004]", async () => {
    const { stub } = await signedIn();
    stub.set("PATCH /api/v1/me", () => json(profile({ preferences: { language: "fr" } })));
    await userEvent.click(screen.getByRole("button", { name: "Amina Moreau" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Language, theme and density…" }));
    const dialog = screen.getByRole("dialog", { name: "Language, theme and density" });
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Language" }));
    await userEvent.click(screen.getByRole("option", { name: "Français" }));
    await screen.findByRole("dialog", { name: "Langue, thème et densité" });
    expect(screen.getByRole("link", { name: "Accueil" })).toBeTruthy();
    expect(document.documentElement.lang).toBe("fr");
    const change = stub.requests.find((request) => request.method === "PATCH");
    expect(await change?.json()).toEqual({ language: "fr" });
  });

  it("shows a refused change where it was made, with the reason and the reference [NFR-REL-007]", async () => {
    const { stub } = await signedIn();
    stub.set("PATCH /api/v1/me", () =>
      problem(422, "validation_failed", {
        title: "The value is not valid",
        detail: "Choose a listed format.",
      }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Amina Moreau" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Language, theme and density…" }));
    const dialog = screen.getByRole("dialog", { name: "Language, theme and density" });
    await userEvent.click(within(dialog).getByRole("radio", { name: "Dark" }));
    const alert = await within(dialog).findByRole("alert");
    expect(alert.textContent).toContain("The value is not valid");
    expect(alert.textContent).toContain("Choose a listed format.");
    expect(alert.textContent).toContain(`Reference: ${REFERENCE}`);
    expect(document.documentElement.dataset.theme).toBeUndefined();
  });

  it("changes how numbers and dates are written with the regional format [FR-NAV-006]", async () => {
    const { stub } = await signedIn();
    stub.set("PATCH /api/v1/me", () =>
      json(profile({ preferences: { regional_format: "de-DE" } })),
    );
    await userEvent.click(screen.getByRole("button", { name: "Amina Moreau" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Language, theme and density…" }));
    expect(screen.getByText("Example: 1,234,567.89 · 31 Mar 2026")).toBeTruthy();
    await userEvent.click(screen.getByRole("combobox", { name: "Regional format" }));
    await userEvent.click(screen.getByRole("option", { name: "German (Germany)" }));
    expect(await screen.findByText("Example: 1.234.567,89 · 31.03.2026")).toBeTruthy();
  });

  it("applies the theme and density chosen [FR-NAV-007]", async () => {
    const { stub } = await signedIn();
    stub.set("PATCH /api/v1/me", async (request) =>
      json(profile({ preferences: (await request.json()) as object })),
    );
    await userEvent.click(screen.getByRole("button", { name: "Amina Moreau" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Language, theme and density…" }));
    await userEvent.click(screen.getByRole("radio", { name: "Dark" }));
    await waitFor(() => {
      expect(document.documentElement.dataset.theme).toBe("dark");
    });
    await userEvent.click(screen.getByRole("radio", { name: "Comfortable" }));
    await waitFor(() => {
      expect(document.documentElement.dataset.density).toBe("comfortable");
    });
    expect(document.documentElement.dataset.theme).toBeUndefined();
  });

  it("takes every visible text from the translation files, as the pseudo-locale shows [NFR-USE-004]", async () => {
    serve({ "GET /api/v1/me": () => json(profile({ is_platform_admin: true })) });
    const { container } = renderApp("/nowhere", { pseudoLocale: true });
    await screen.findByRole("navigation");
    const data = new Set(["Amina Moreau", "Sales team"]);
    const outside: string[] = [];
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
      const text = node.textContent?.trim() ?? "";
      if (/\p{L}/u.test(text) && !data.has(text) && !/^\[.*\]$/u.test(text)) {
        outside.push(text);
      }
    }
    for (const element of container.querySelectorAll("[aria-label], [placeholder], [title]")) {
      for (const name of ["aria-label", "placeholder", "title"]) {
        const value = element.getAttribute(name);
        if (value !== null && !data.has(value) && !/^\[.*\]$/u.test(value)) {
          outside.push(`${name}=${value}`);
        }
      }
    }
    expect(outside).toEqual([]);
  });
});

describe("keyboard", () => {
  it("offers the skip link first, which moves to the content [FR-NAV-008]", async () => {
    await signedIn("/nowhere");
    await userEvent.tab();
    const skip = screen.getByRole("link", { name: "Skip to content" });
    expect(document.activeElement).toBe(skip);
    expect(skip.getAttribute("href")).toBe("#dl-content");
  });

  it("reaches every control of the shell with Tab [FR-NAV-008]", async () => {
    await signedIn("/nowhere");
    const reached: string[] = [];
    for (let step = 0; step < 30; step += 1) {
      await userEvent.tab();
      const active = document.activeElement as HTMLElement;
      const name = active.getAttribute("aria-label") ?? active.textContent;
      if (reached.includes(name)) {
        break;
      }
      reached.push(name);
    }
    expect(reached).toEqual(
      expect.arrayContaining([
        "Skip to content",
        "DataLab",
        "Keyboard shortcuts",
        "Notifications",
        "Amina Moreau",
        "Home",
        "Favourites",
        "Sales team",
        "Personal workspace",
        "Jobs",
        "Collapse the side bar",
        "Go to Home",
      ]),
    );
    expect(document.activeElement?.tagName).not.toBe("BODY");
  });

  it("opens the help panel with ?, listing every shortcut [FR-NAV-008]", async () => {
    await signedIn();
    await userEvent.keyboard("?");
    const panel = screen.getByRole("dialog", { name: "Keyboard shortcuts" });
    const rows = within(panel)
      .getAllByRole("row")
      .slice(1)
      .map((row) => row.textContent);
    expect(rows).toEqual([
      "?Show the keyboard shortcuts",
      "Ctrl+KOpen search",
      "G then HGo to Home",
      "Ctrl+BExpand or collapse the side bar",
    ]);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Keyboard shortcuts" }));
    expect(screen.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeTruthy();
  });

  it("opens the search palette with Ctrl+K, even from a field, and searches on Enter [FR-NAV-008]", async () => {
    const { router } = await signedIn();
    await userEvent.click(screen.getByRole("searchbox", { name: "Search everything" }));
    await userEvent.keyboard("{Control>}k{/Control}");
    const palette = screen.getByRole("dialog", { name: "Search" });
    expect(document.activeElement).toBe(within(palette).getByRole("combobox"));
    await userEvent.keyboard("sales{Enter}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(router.state.location.pathname).toBe("/search");
    expect(router.state.location.search).toBe("?q=sales");
  });

  it("goes Home with G then H, but not while typing, and moves focus to the new screen [FR-NAV-008]", async () => {
    const { router } = await signedIn(`/w/${PERSONAL}`);
    await userEvent.click(screen.getByRole("searchbox"));
    await userEvent.keyboard("gh");
    expect(router.state.location.pathname).toBe(`/w/${PERSONAL}`);
    (document.activeElement as HTMLElement).blur();
    await userEvent.keyboard("gh");
    expect(router.state.location.pathname).toBe("/");
    expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1 }));
  });

  it("collapses and expands the side bar with Ctrl+B, and remembers it [FR-NAV-008]", async () => {
    await signedIn();
    await userEvent.keyboard("{Control>}b{/Control}");
    expect(
      screen.getByRole("button", { name: "Expand the side bar" }).getAttribute("aria-expanded"),
    ).toBe("false");
    expect(window.localStorage.getItem("datalab.sideBar.collapsed")).toBe("true");
    await userEvent.click(screen.getByRole("button", { name: "Expand the side bar" }));
    expect(
      screen.getByRole("button", { name: "Collapse the side bar" }).getAttribute("aria-expanded"),
    ).toBe("true");
  });

  it("opens the notification entry from the keyboard; it is empty for now", async () => {
    await signedIn();
    screen.getByRole("button", { name: "Notifications" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(
      within(screen.getByRole("dialog", { name: "Notifications" })).getByText(
        "No notifications yet.",
      ),
    ).toBeTruthy();
  });
});
