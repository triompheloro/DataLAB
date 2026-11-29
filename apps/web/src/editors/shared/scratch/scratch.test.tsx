// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// The test-only scratch editor on two stores of one document, against the in-memory sync
// service: what two browsers do in the end-to-end stories (WP-M1-39), without a browser.
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it } from "vitest";

import { browser, newServer } from "../../../doc/fixtures.js";
import type { DocumentStore } from "../../../doc/index.js";
import { I18nProvider } from "../../../i18n/I18nProvider.js";
import { useContent, usePeople, useStatus } from "../useDocument.js";
import { ScratchBody, ScratchToolbar, ScratchVersion, SCRATCH_MARKER } from "./ScratchEditor.js";

afterEach(cleanup);

function Editor({ store }: { store: DocumentStore }) {
  const status = useStatus(store);
  const people = usePeople(store);
  useContent(store);
  return (
    <>
      <ScratchToolbar store={store} readOnly={status.readOnly} />
      <ScratchBody store={store} readOnly={status.readOnly} people={people} />
    </>
  );
}

function show(store: DocumentStore) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <I18nProvider language="en" region="en-GB">
        <Editor store={store} />
      </I18nProvider>
    </QueryClientProvider>,
  );
}

function names(id: string): Promise<string | undefined> {
  return Promise.resolve(id === "u-bob" ? "Bob" : id === "u-ada" ? "Ada" : undefined);
}

async function ready(...stores: DocumentStore[]): Promise<void> {
  for (const store of stores) await store.start();
  await waitFor(() => {
    for (const store of stores) expect(store.status.connection).toBe("connected");
  });
}

describe("the scratch editor", () => {
  it("carries the marker the production build check looks for [NFR-USE-005]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ready(ada.store);
    show(ada.store);
    expect(document.querySelector(`[data-editor="${SCRATCH_MARKER}"]`)).not.toBeNull();
    ada.store.close();
  });

  it("shows an item added in one browser in the other without reloading [FR-COLLAB-006]", async () => {
    const user = userEvent.setup();
    const server = newServer();
    const ada = browser(server, "u-ada", { names });
    const bob = browser(server, "u-bob", { names });
    await ready(ada.store, bob.store);
    show(ada.store);
    const second = show(bob.store);
    const [first] = screen.getAllByRole("textbox", { name: "New item" });
    expect(first).toBeDefined();
    await user.type(first as HTMLElement, "Write the plan{Enter}");
    await waitFor(() => {
      expect(
        within(second.container).getByRole("textbox", { name: "Text of Write the plan" }),
      ).toBeTruthy();
    });
    ada.store.close();
    bob.store.close();
  });

  it("shows what the other person has selected, with their name [FR-COLLAB-004]", async () => {
    const user = userEvent.setup();
    const server = newServer();
    const ada = browser(server, "u-ada", { names });
    const bob = browser(server, "u-bob", { names });
    await ready(ada.store, bob.store);
    const adaView = show(ada.store);
    const bobView = show(bob.store);
    await user.type(
      within(adaView.container).getByRole("textbox", { name: "New item" }),
      "Review{Enter}",
    );
    const field = await within(bobView.container).findByRole("textbox", { name: "Text of Review" });
    await user.click(field);
    await waitFor(() => {
      expect(within(adaView.container).getByText("Selected by Bob")).toBeTruthy();
    });
    expect(within(bobView.container).queryByText("Selected by Bob")).toBeNull();
    ada.store.close();
    bob.store.close();
  });

  it("undoes only the user's own change, leaving the other's intact [FR-COLLAB-005]", async () => {
    const user = userEvent.setup();
    const server = newServer();
    const ada = browser(server, "u-ada", { names });
    const bob = browser(server, "u-bob", { names });
    await ready(ada.store, bob.store);
    const adaView = show(ada.store);
    const bobView = show(bob.store);
    await user.type(
      within(adaView.container).getByRole("textbox", { name: "New item" }),
      "Ada's item{Enter}",
    );
    await within(bobView.container).findByRole("textbox", { name: "Text of Ada's item" });
    await user.type(
      within(bobView.container).getByRole("textbox", { name: "New item" }),
      "Bob's item{Enter}",
    );
    await within(adaView.container).findByRole("textbox", { name: "Text of Bob's item" });
    await user.click(within(adaView.container).getByRole("button", { name: "Undo" }));
    await waitFor(() => {
      expect(
        within(bobView.container).queryByRole("textbox", { name: "Text of Ada's item" }),
      ).toBeNull();
    });
    expect(
      within(bobView.container).getByRole("textbox", { name: "Text of Bob's item" }),
    ).toBeTruthy();
    expect(
      within(adaView.container).getByRole("textbox", { name: "Text of Bob's item" }),
    ).toBeTruthy();
    // Bob has nothing of Ada's to undo: his own last change is still his to undo.
    await user.click(within(adaView.container).getByRole("button", { name: "Redo" }));
    await within(bobView.container).findByRole("textbox", { name: "Text of Ada's item" });
    ada.store.close();
    bob.store.close();
  });

  it("keeps editing offline and converges on reconnection with no change lost [FR-COLLAB-006]", async () => {
    const user = userEvent.setup();
    const server = newServer();
    const ada = browser(server, "u-ada", { names });
    const bob = browser(server, "u-bob", { names });
    await ready(ada.store, bob.store);
    const adaView = show(ada.store);
    const bobView = show(bob.store);
    server.cut();
    await waitFor(() => {
      expect(ada.store.status.connection).not.toBe("connected");
    });
    await user.type(
      within(adaView.container).getByRole("textbox", { name: "New item" }),
      "Offline item{Enter}",
    );
    expect(
      within(adaView.container).getByRole("textbox", { name: "Text of Offline item" }),
    ).toBeTruthy();
    expect(ada.store.status.saved).toBe(false);
    server.restore();
    ada.store.retryNow();
    bob.store.retryNow();
    await within(bobView.container).findByRole(
      "textbox",
      { name: "Text of Offline item" },
      { timeout: 8000 },
    );
    await waitFor(() => {
      expect(ada.store.status.saved).toBe(true);
    });
    ada.store.close();
    bob.store.close();
  }, 20_000);

  it("cannot be edited when the access is read-only [FR-COLLAB-006]", async () => {
    const server = newServer();
    const carol = browser(server, "u-carol");
    carol.access = "read";
    await ready(carol.store);
    const view = show(carol.store);
    expect(
      within(view.container).getByRole<HTMLInputElement>("textbox", { name: "New item" }).readOnly,
    ).toBe(true);
    expect(
      within(view.container).getByRole<HTMLButtonElement>("button", { name: "Add item" }).disabled,
    ).toBe(true);
    carol.store.close();
  });
});

describe("a version of the scratch document, compared", () => {
  // The anchors the server's diff gives (crates/dl-doc/src/tests/diffing.rs): a changed field is
  // `items/<id>/<field>`; the bare `items/<id>` names an element added, removed or moved.
  const content = {
    content: {
      title: "Plan",
      items: [
        { id: "i_text01", text: "Edited", done: false },
        { id: "i_done01", text: "Ticked", done: true },
        { id: "i_added1", text: "New", done: false },
        { id: "i_same01", text: "Same", done: false },
      ],
    },
  };

  it("outlines an item whose field differs, one that was added, and the title [FR-VER-002]", () => {
    const changes = new Map<string, "added" | "removed" | "changed">([
      ["items/i_text01/text", "changed"],
      ["items/i_done01/done", "changed"],
      ["items/i_added1", "added"],
      ["title", "changed"],
    ]);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <I18nProvider language="en" region="en-GB">
          <ScratchVersion version={{ number: 2, content, changes }} />
        </I18nProvider>
      </QueryClientProvider>,
    );
    const outlined = (text: string) =>
      screen.getByText(text).closest("[data-change]")?.getAttribute("data-change") ?? null;
    expect(outlined("Edited")).toBe("changed");
    expect(outlined("Ticked")).toBe("changed");
    expect(outlined("New")).toBe("added");
    expect(outlined("Plan")).toBe("changed");
    expect(screen.getByText("Same").closest("[data-change]")).toBeNull();
  });
});
