// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// The editor frame (WP-M1-39, criterion 6): its regions, its states, its banners, the keyboard
// and the automatic accessibility rules, in both themes.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../../tests/axe.js";
import { json, serve } from "../../../tests/harness.js";
import type { DocumentStore } from "../../doc/index.js";
import { EditorFrame } from "./EditorFrame.js";
import { EditorServicesContext } from "./services.js";
import { frameProps, object, person, renderIn, SETTLED, WORKSPACE } from "./testing.js";

beforeEach(() => {
  document.cookie = "__Host-dl_csrf=forgery-token; Secure; Path=/";
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(Response.json({ items: [] }))),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  delete document.documentElement.dataset.theme;
});

// The frame's slots are filled by the editors; these stand in for them.
const STAND_IN = {
  share: "Share dialog stand-in",
  action: "Editor action",
  switch: "Switch slot",
  panel: "Panel content",
  main: "Main area",
};

function frame(change: Parameters<typeof frameProps>[0] = {}, language: "en" | "fr" = "en") {
  return renderIn(
    <EditorServicesContext.Provider
      value={{
        Share: ({ onClose }) => (
          <button
            type="button"
            onClick={() => {
              onClose();
            }}
          >
            {STAND_IN.share}
          </button>
        ),
      }}
    >
      <EditorFrame
        {...frameProps(change)}
        toolbar={<button type="button">{STAND_IN.action}</button>}
        codeSwitch={<span>{STAND_IN.switch}</span>}
        panels={[{ id: "details", label: "Details", content: <p>{STAND_IN.panel}</p> }]}
      >
        <p>{STAND_IN.main}</p>
      </EditorFrame>
    </EditorServicesContext.Provider>,
    language,
  );
}

describe("the regions of the frame", () => {
  it("holds the way back, the title, the save state, the people, Share, the toolbar, the main area, the right panel and the status bar [NFR-USE-005]", async () => {
    frame({ people: [person("u-ada", "Ada Lovelace"), person("u-bob", undefined, "presence-2")] });
    const bar = screen.getByRole("group", { name: "Document" });
    expect(within(bar).getByRole("button", { name: "Back to folder" })).toBeTruthy();
    expect(within(bar).getByRole("heading", { level: 1, name: "Quarterly plan" })).toBeTruthy();
    expect(within(bar).getByRole("status").textContent).toContain("Saved");
    const people = within(bar).getByRole("list", { name: "People here" });
    expect(within(people).getByText("Ada Lovelace")).toBeTruthy();
    expect(within(people).getByText("Someone")).toBeTruthy();
    expect(within(bar).getByRole("button", { name: "Share" })).toBeTruthy();
    const crumbs = within(bar).getByRole("navigation", { name: "Location" });
    expect(within(crumbs).getByRole("link", { name: "Sales team" })).toBeTruthy();
    expect(screen.getByRole("toolbar", { name: "Toolbar" }).textContent).toContain("Editor action");
    expect(screen.getByText("Switch slot")).toBeTruthy();
    expect(screen.getByText("Main area")).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Details" })).toBeTruthy();
    expect(screen.getByText("Panel content")).toBeTruthy();
    expect(screen.getByRole("group", { name: "Document status" }).textContent).toContain(
      "Connected",
    );
    await userEvent.click(within(bar).getByRole("button", { name: "Share" }));
    expect(screen.getByRole("button", { name: "Share dialog stand-in" })).toBeTruthy();
  });

  it("shows the save state of each connection [FR-COLLAB-006]", () => {
    const states: [Partial<typeof SETTLED>, string][] = [
      [{}, "Saved"],
      [{ saved: false }, "Saving…"],
      [{ connection: "connecting" }, "Connecting…"],
      [{ connection: "reconnecting" }, "Reconnecting…"],
      [{ connection: "offline", saved: false }, "Offline — changes kept"],
      [{ connection: "closed" }, "Disconnected"],
    ];
    for (const [change, text] of states) {
      const view = frame({ status: { ...SETTLED, ...change } });
      expect(screen.getByRole("group", { name: "Document" }).textContent).toContain(text);
      view.unmount();
    }
  });

  it("is in French when the user's language is [NFR-USE-004]", () => {
    frame({ status: { ...SETTLED, connection: "offline" } }, "fr");
    expect(screen.getByRole("button", { name: "Retour au dossier" })).toBeTruthy();
    expect(screen.getByRole("group", { name: "Document" }).textContent).toContain(
      "Hors ligne — modifications conservées",
    );
    expect(screen.getByRole("button", { name: "Partager" })).toBeTruthy();
  });

  it("offers Share only to someone who manages the document, and renaming to someone who edits [FR-WS-032]", () => {
    frame({ object: object({ my_permission: "edit" }) });
    expect(screen.queryByRole("button", { name: "Share" })).toBeNull();
    expect(screen.getByRole("button", { name: "Rename" })).toBeTruthy();
    cleanup();
    frame({ object: object({ my_permission: "view" }) });
    expect(screen.queryByRole("button", { name: "Rename" })).toBeNull();
  });
});

describe("renaming", () => {
  it("renames from the title with the keyboard, against the version it read [FR-NAV-004]", async () => {
    const user = userEvent.setup();
    const { requests } = serve({
      [`PATCH /api/v1/objects/${object().id}`]: () => json(object({ name: "Annual plan" })),
    });
    frame();
    screen.getByRole("button", { name: "Rename" }).focus();
    await user.keyboard("{Enter}");
    const field = screen.getByRole("textbox", { name: "Name" });
    expect(document.activeElement).toBe(field);
    await user.clear(field);
    await user.type(field, "Annual plan{Enter}");
    await waitFor(() => {
      expect(requests.some((request) => request.method === "PATCH")).toBe(true);
    });
    const patch = requests.find((request) => request.method === "PATCH");
    expect(patch?.headers.get("If-Match")).toBe('W/"1"');
    expect(await patch?.json()).toEqual({ name: "Annual plan" });
  });

  it("leaves the name alone on Escape [FR-NAV-004]", async () => {
    const user = userEvent.setup();
    frame();
    await user.click(screen.getByRole("button", { name: "Rename" }));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("textbox", { name: "Name" })).toBeNull();
    expect(screen.getByRole("heading", { level: 1, name: "Quarterly plan" })).toBeTruthy();
  });
});

function fakeStore(unsent: Uint8Array | null) {
  const dismissDiscarded = vi.fn();
  const store = {
    unsentChanges: () => unsent,
    dismissDiscarded,
    observe: () => () => undefined,
  } as unknown as DocumentStore;
  return { store, dismissDiscarded };
}

describe("the banners of the document's state", () => {
  it("says that the document is offline and the changes are kept [FR-COLLAB-006]", () => {
    frame({ status: { ...SETTLED, connection: "offline", saved: false } });
    expect(
      screen.getByText(/You are offline\. Your changes are kept on this device/u),
    ).toBeTruthy();
  });

  it("says that a viewer cannot edit [FR-COLLAB-006]", () => {
    frame({ status: { ...SETTLED, access: "read", readOnly: true } });
    expect(screen.getByText("You can read this document but not edit it.")).toBeTruthy();
  });

  it("becomes read-only when permission is removed, keeps the unsent changes and copies them [FR-COLLAB-006]", async () => {
    const written = vi.fn(() => Promise.resolve());
    const user = userEvent.setup();
    const { store } = fakeStore(new Uint8Array([1, 2, 3]));
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: written },
      configurable: true,
    });
    frame({
      store,
      status: { ...SETTLED, access: "read", readOnly: true, permissionLost: true, saved: false },
    });
    expect(screen.getByText(/You can no longer edit this document/u)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Copy unsent changes" }));
    expect(written).toHaveBeenCalledWith(btoa("\u0001\u0002\u0003"));
    expect(await screen.findByText("Unsent changes copied.")).toBeTruthy();
  });

  it("offers no copy when nothing is unsent [FR-COLLAB-006]", () => {
    const { store } = fakeStore(null);
    frame({ store, status: { ...SETTLED, access: "read", readOnly: true, permissionLost: true } });
    expect(screen.queryByRole("button", { name: "Copy unsent changes" })).toBeNull();
  });

  it("shows the too-large read-only state with the copy of the unsent changes (issue 166, decision 8) [FR-COLLAB-006]", () => {
    const { store } = fakeStore(new Uint8Array([9]));
    frame({ store, status: { ...SETTLED, readOnly: true, reason: "too_large", saved: false } });
    expect(screen.getByText(/too large to send your changes/u)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Copy unsent changes" })).toBeTruthy();
  });

  it("says that the document waits for the server's copy after a refused change (issue 168) [FR-COLLAB-006]", () => {
    frame({ status: { ...SETTLED, readOnly: true } });
    expect(screen.getByText(/Waiting for the server's copy/u)).toBeTruthy();
  });

  it("says why changes were discarded, until the user dismisses it (issue 166, decision 9) [FR-COLLAB-006]", async () => {
    const user = userEvent.setup();
    for (const [reason, text] of [
      ["rejected", /server refused your changes/u],
      ["conflict", /conflicted with the document/u],
      ["invalid", /not valid and was discarded/u],
    ] as const) {
      const { store, dismissDiscarded } = fakeStore(null);
      const view = frame({ store, status: { ...SETTLED, discarded: reason } });
      expect(screen.getByText(text)).toBeTruthy();
      await user.click(screen.getByRole("button", { name: "Dismiss" }));
      expect(dismissDiscarded).toHaveBeenCalledOnce();
      view.unmount();
    }
  });

  it("asks for a reload when the document's schema is newer, and says when the browser could not keep a copy [FR-COLLAB-006]", () => {
    frame({
      status: { ...SETTLED, readOnly: true, reason: "reload_required", storageFailed: true },
    });
    expect(screen.getByRole("button", { name: "Reload" })).toBeTruthy();
    expect(screen.getByText(/could not keep a copy of your changes/u)).toBeTruthy();
  });
});

describe("keyboard and accessibility", () => {
  it("reaches the controls of the document bar in reading order with the Tab key [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    frame({ people: [person("u-ada", "Ada Lovelace")] });
    const order: string[] = [];
    for (let step = 0; step < 12; step += 1) {
      await user.tab();
      const focused = document.activeElement;
      order.push(focused?.getAttribute("aria-label") ?? focused?.textContent.trim() ?? "");
    }
    const wanted = [
      "Sales team",
      "Back to folder",
      "Rename",
      "Ada Lovelace",
      "Share",
      "Editor action",
    ];
    let from = 0;
    for (const name of wanted) {
      const at = order.findIndex((found, index) => index >= from && found.includes(name));
      expect(at, name).toBeGreaterThanOrEqual(from);
      from = at + 1;
    }
  });

  it("has no automatic accessibility violation, in both themes, with every banner shown [NFR-USE-002]", async () => {
    const { store } = fakeStore(new Uint8Array([1]));
    const view = frame({
      store,
      people: [person("u-ada", "Ada Lovelace")],
      status: {
        ...SETTLED,
        connection: "offline",
        readOnly: true,
        permissionLost: true,
        access: "read",
        discarded: "rejected",
        storageFailed: true,
        saved: false,
      },
    });
    for (const theme of ["light", "dark"]) {
      document.documentElement.dataset.theme = theme;
      expect(await axe(view.container), theme).toEqual([]);
    }
  });

  it("names the workspace of the open document in the breadcrumb [FR-NAV-005]", () => {
    frame();
    expect(screen.getByRole("link", { name: WORKSPACE.name }).getAttribute("href")).toBe(
      `/w/${WORKSPACE.id}`,
    );
  });
});
