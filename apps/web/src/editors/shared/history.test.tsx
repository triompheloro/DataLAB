// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// The history panel and the publication controls of the editor frame (WP-M1-42; SCR-SHELL-06):
// the history grouped by day, a version read-only under its banner, the comparison, the restore,
// publishing with its problems, the draft indicator and discarding after a confirmation.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../../tests/axe.js";
import { json, problem, serve } from "../../../tests/harness.js";
import type { DocumentStore } from "../../doc/index.js";
import { EditorFrame } from "./EditorFrame.js";
import { frameProps, object, renderIn, SETTLED } from "./testing.js";

const ID = object().id;
const DOCUMENT = `/api/v1/documents/${ID}`;
const ADA = "00000000-0000-4000-8000-0000000000aa";
const BOB = "00000000-0000-4000-8000-0000000000bb";

const VERSIONS = {
  published_number: 3,
  items: [
    {
      number: 4,
      at: "2026-03-12T14:02:00Z",
      kind: "automatic",
      name: null,
      authors: [ADA, BOB],
      is_published: false,
    },
    {
      number: 3,
      at: "2026-03-12T09:30:00Z",
      kind: "named",
      name: null,
      authors: [ADA],
      is_published: true,
    },
    {
      number: 2,
      at: "2026-03-11T17:45:00Z",
      kind: "named",
      name: "Before the review",
      authors: [BOB],
      is_published: false,
    },
  ],
};
const USERS = {
  items: [
    { id: ADA, display_name: "Ada Lovelace" },
    { id: BOB, display_name: "Bob Martin" },
  ],
};

// The times of the history are shown in the time zone of the machine: pinned, so that the days
// they fall on do not depend on where the test runs.
beforeAll(() => {
  process.env["TZ"] = "UTC";
});

beforeEach(() => {
  document.cookie = "__Host-dl_csrf=forgery-token; Secure; Path=/";
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  delete document.documentElement.dataset.theme;
});

// The editor's own parts, which the frame is given.
const STAND_IN = { main: "Main area", list: "Shown version" };

type Routes = Parameters<typeof serve>[0];

function stub(routes: Routes = {}) {
  return serve({
    "GET /api/v1/users": () => json(USERS),
    [`GET ${DOCUMENT}/versions`]: () => json(VERSIONS),
    [`GET ${DOCUMENT}/versions/3/diff`]: () =>
      json({ changes: [{ path: "items/i_aaaaaa", change: "changed" }] }),
    [`GET ${DOCUMENT}/versions/2/diff`]: (request) =>
      json({
        changes:
          new URL(request.url).searchParams.get("against") === "draft"
            ? [
                { path: "items/i_gone01", change: "added" },
                { path: "title", change: "changed" },
              ]
            : [],
      }),
    [`GET ${DOCUMENT}/content`]: () =>
      json({ content: { title: "Old title", items: [{ id: "i_gone01", text: "Old item" }] } }),
    "GET /api/v1/folders/x": () => json({}),
    ...routes,
  });
}

function frame(change: Parameters<typeof frameProps>[0] = {}, language: "en" | "fr" = "en") {
  return renderIn(
    <EditorFrame
      {...frameProps(change)}
      renderVersion={(version) => (
        <ul aria-label={STAND_IN.list}>
          {[...version.changes].map(([path, kind]) => (
            <li key={path}>{`${path} ${kind}`}</li>
          ))}
        </ul>
      )}
    >
      <p>{STAND_IN.main}</p>
    </EditorFrame>,
    language,
  );
}

async function openHistory() {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "History" }));
  return user;
}

describe("the history", () => {
  it("lists the versions by day with time, authors, name and the Published chip [FR-VER-001]", async () => {
    stub();
    frame();
    await openHistory();
    const panel = screen.getByRole("tabpanel");
    expect(await within(panel).findByRole("heading", { name: /12 Mar 2026/u })).toBeTruthy();
    expect(within(panel).getByRole("heading", { name: /11 Mar 2026/u })).toBeTruthy();
    const rows = within(panel).getAllByRole("button", { pressed: false });
    expect(rows).toHaveLength(3);
    expect(rows[0]?.textContent).toContain("Ada Lovelace, Bob Martin");
    expect(rows[1]?.textContent).toContain("Published");
    expect(rows[2]?.textContent).toContain("Before the review");
    expect(rows[2]?.textContent).toContain("Bob Martin");
    expect(within(panel).getAllByText("Published")).toHaveLength(1);
  });

  it("says when it is loading, empty, unavailable or not allowed [FR-VER-001]", async () => {
    stub({ [`GET ${DOCUMENT}/versions`]: () => json({ items: [], published_number: null }) });
    frame();
    await openHistory();
    expect(await screen.findByText(/No version yet/u)).toBeTruthy();
    cleanup();
    stub({ [`GET ${DOCUMENT}/versions`]: () => problem(500, "internal_error") });
    frame();
    await openHistory();
    expect(await screen.findByText("The history could not be loaded.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
    cleanup();
    stub({ [`GET ${DOCUMENT}/versions`]: () => problem(403, "permission_denied") });
    frame();
    await openHistory();
    expect(await screen.findByText(/may not see the history/u)).toBeTruthy();
  });

  it("is in French when the language is French [FR-VER-001]", async () => {
    stub();
    frame({}, "fr");
    await userEvent.click(screen.getByRole("button", { name: "Historique" }));
    expect(await screen.findByText("Publiée")).toBeTruthy();
  });

  it("offers history and publication to someone who can edit, not to a viewer [FR-VER-001] [FR-VER-003]", () => {
    stub();
    frame({ object: object({ my_permission: "view" }) });
    expect(screen.queryByRole("button", { name: "History" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Publish" })).toBeNull();
  });
});

describe("a version, read-only", () => {
  it("opens under its banner, which can be closed, from the keyboard [FR-VER-002]", async () => {
    stub();
    frame();
    const user = await openHistory();
    const row = await screen.findByRole("button", { name: /Before the review/u });
    row.focus();
    await user.keyboard("{Enter}");
    const banner = await screen.findByText(/Viewing version of 11 Mar 2026/u);
    expect(banner).toBeTruthy();
    expect(screen.queryByText(STAND_IN.main)).toBeNull();
    expect(screen.getByRole("button", { name: "Restore this version" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Compare with current" })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.getByText(STAND_IN.main)).toBeTruthy();
  });

  it("outlines and lists what differs from the current document when comparing [FR-VER-002]", async () => {
    const server = stub();
    frame();
    const user = await openHistory();
    await user.click(await screen.findByRole("button", { name: /Before the review/u }));
    await user.click(await screen.findByRole("button", { name: "Compare with current" }));
    const shown = await screen.findByRole("list", { name: STAND_IN.list });
    expect(await within(shown).findByText("items/i_gone01 added")).toBeTruthy();
    expect(within(shown).getByText("title changed")).toBeTruthy();
    const panel = screen.getByRole("tabpanel");
    expect(await within(panel).findByText("Only in this version")).toBeTruthy();
    expect(within(panel).getByText("Different")).toBeTruthy();
    expect(
      server.requests.some((request) => request.url.includes("/versions/2/diff?against=draft")),
    ).toBe(true);
    await user.click(screen.getByRole("button", { name: "Stop comparing" }));
    expect(screen.queryByText("Only in this version")).toBeNull();
  });

  it("restores a version: asks the server, follows the command, then shows the document [FR-VER-002]", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let polls = 0;
    const server = stub({
      [`POST ${DOCUMENT}/versions/2/restore`]: () =>
        json({ id: "c1", kind: "restore", state: "pending", version: null, reason: null }, 202),
      [`GET ${DOCUMENT}/commands/c1`]: () => {
        polls += 1;
        return json({
          id: "c1",
          kind: "restore",
          state: polls < 2 ? "pending" : "done",
          version: 5,
          reason: null,
        });
      },
    });
    frame();
    const user = await openHistory();
    await user.click(await screen.findByRole("button", { name: /Before the review/u }));
    await user.click(await screen.findByRole("button", { name: "Restore this version" }));
    await vi.advanceTimersByTimeAsync(300);
    expect(await screen.findByText(/Version restored/u)).toBeTruthy();
    expect(screen.getByText(STAND_IN.main)).toBeTruthy();
    expect(polls).toBe(2);
    expect(server.requests.filter((request) => request.method === "POST")).toHaveLength(1);
  });

  it("says the restore is still in progress, not that the document is unchanged, when the command does not answer in time [FR-VER-002]", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = stub({
      [`POST ${DOCUMENT}/versions/2/restore`]: () =>
        json({ id: "c4", kind: "restore", state: "pending", version: null, reason: null }, 202),
      [`GET ${DOCUMENT}/commands/c4`]: () =>
        json({ id: "c4", kind: "restore", state: "pending", version: null, reason: null }),
    });
    frame();
    const user = await openHistory();
    await user.click(await screen.findByRole("button", { name: /Before the review/u }));
    await user.click(await screen.findByRole("button", { name: "Restore this version" }));
    await vi.advanceTimersByTimeAsync(31_000);
    expect(await screen.findByText(/restore is still in progress/u)).toBeTruthy();
    expect(screen.queryByText(/The document is unchanged/u)).toBeNull();
    // The history is read again later: the command may have landed.
    const before = server.requests.filter((request) =>
      request.url.endsWith("/versions?limit=50"),
    ).length;
    await vi.advanceTimersByTimeAsync(11_000);
    expect(
      server.requests.filter((request) => request.url.includes("/versions?limit=50")).length,
    ).toBeGreaterThan(before);
  });

  it("keeps the version open and says so when the restore fails [FR-VER-002]", async () => {
    stub({
      [`POST ${DOCUMENT}/versions/2/restore`]: () =>
        json(
          { id: "c2", kind: "restore", state: "failed", version: null, reason: "too_large" },
          202,
        ),
    });
    frame();
    const user = await openHistory();
    await user.click(await screen.findByRole("button", { name: /Before the review/u }));
    await user.click(await screen.findByRole("button", { name: "Restore this version" }));
    expect(await screen.findByText(/too large to restore/u)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Restore this version" })).toBeTruthy();
  });

  it("says when the version cannot be opened [FR-VER-002]", async () => {
    stub({ [`GET ${DOCUMENT}/content`]: () => problem(404, "not_found") });
    frame();
    const user = await openHistory();
    await user.click(await screen.findByRole("button", { name: /Before the review/u }));
    expect(await screen.findByText("This version could not be opened.")).toBeTruthy();
  });
});

describe("publishing and discarding", () => {
  function state(published: number | null, changes: number) {
    return {
      [`GET ${DOCUMENT}/versions`]: () => json({ ...VERSIONS, published_number: published }),
      [`GET ${DOCUMENT}/versions/${String(published ?? 0)}/diff`]: () =>
        json({
          changes: Array.from({ length: changes }, (_, at) => ({
            path: `items/i_${String(at)}`,
            change: "changed",
          })),
        }),
    };
  }

  it("shows Draft before the first publication, Published when the draft is what viewers read, Unpublished changes otherwise [FR-VER-003]", async () => {
    stub(state(null, 0));
    frame();
    expect(await screen.findByText("Draft")).toBeTruthy();
    cleanup();
    stub(state(3, 0));
    frame();
    expect(await screen.findByText("Published")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Discard changes" })).toBeNull();
    cleanup();
    stub(state(3, 2));
    frame();
    expect(await screen.findByText("Unpublished changes")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Discard changes" })).toBeTruthy();
  });

  it("lists the problems that refuse the publication and publishes nothing [FR-VER-003]", async () => {
    const server = stub({
      ...state(3, 2),
      [`POST ${DOCUMENT}/validate`]: () =>
        json({ problems: [{ path: "items/i_aaaaaa/text", code: "empty_text" }] }),
    });
    frame();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Publish" }));
    const dialog = await screen.findByRole("dialog", {
      name: "This document cannot be published yet",
    });
    expect(within(dialog).getByText("items/i_aaaaaa/text")).toBeTruthy();
    expect(within(dialog).getByText(/empty_text/u)).toBeTruthy();
    expect(server.requests.some((request) => request.url.endsWith("/publish"))).toBe(false);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("lists the problems when the server refuses at the moment of publishing [FR-VER-003]", async () => {
    let checks = 0;
    stub({
      ...state(3, 2),
      [`POST ${DOCUMENT}/validate`]: () => {
        checks += 1;
        return json({ problems: checks > 1 ? [{ path: "title", code: "too_long" }] : [] });
      },
      [`POST ${DOCUMENT}/publish`]: () => problem(422, "validation_failed"),
    });
    frame();
    await userEvent.click(screen.getByRole("button", { name: "Publish" }));
    expect(await screen.findByText(/too_long/u)).toBeTruthy();
  });

  it("publishes, says so and reads the state again [FR-VER-003]", async () => {
    let published = false;
    const server = stub({
      [`GET ${DOCUMENT}/versions`]: () =>
        json({ ...VERSIONS, published_number: published ? 4 : 3 }),
      [`GET ${DOCUMENT}/versions/3/diff`]: () =>
        json({ changes: [{ path: "title", change: "changed" }] }),
      [`GET ${DOCUMENT}/versions/4/diff`]: () => json({ changes: [] }),
      [`POST ${DOCUMENT}/validate`]: () => json({ problems: [] }),
      [`POST ${DOCUMENT}/publish`]: () => {
        published = true;
        return json({ ...VERSIONS.items[0], is_published: true });
      },
    });
    frame();
    expect(await screen.findByText("Unpublished changes")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Publish" }));
    expect(await screen.findByText(/Viewers now see this version/u)).toBeTruthy();
    await waitFor(() => {
      expect(
        within(screen.getByRole("group", { name: "Document" })).getByText("Published"),
      ).toBeTruthy();
    });
    expect(server.requests.filter((request) => request.url.endsWith("/publish"))).toHaveLength(1);
  });

  it("says when the kind's effect is still refreshing (202) [FR-VER-003]", async () => {
    stub({
      ...state(3, 2),
      [`POST ${DOCUMENT}/validate`]: () => json({ problems: [] }),
      [`POST ${DOCUMENT}/publish`]: () => new Response(null, { status: 202 }),
    });
    frame();
    await userEvent.click(screen.getByRole("button", { name: "Publish" }));
    expect(await screen.findByText(/still refreshing/u)).toBeTruthy();
  });

  it("asks before discarding, and discards nothing when cancelled [FR-VER-003]", async () => {
    const server = stub(state(3, 2));
    frame();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Discard changes" }));
    const dialog = screen.getByRole("dialog", { name: "Discard the changes?" });
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(server.requests.some((request) => request.url.endsWith("/discard-changes"))).toBe(false);
  });

  it("discards after the confirmation and follows the command [FR-VER-003]", async () => {
    const server = stub({
      ...state(3, 2),
      [`POST ${DOCUMENT}/discard-changes`]: () =>
        json({ id: "c3", kind: "discard", state: "done", version: 6, reason: null }, 202),
    });
    frame();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Discard changes" }));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Discard changes" }),
    );
    expect(await screen.findByText(/Changes discarded/u)).toBeTruthy();
    expect(
      server.requests.filter((request) => request.url.endsWith("/discard-changes")),
    ).toHaveLength(1);
  });

  it("says the changes were not discarded when the command failed, not that nothing is published [FR-VER-003]", async () => {
    stub({
      ...state(3, 2),
      [`POST ${DOCUMENT}/discard-changes`]: () =>
        json(
          { id: "c5", kind: "discard", state: "failed", version: null, reason: "too_large" },
          202,
        ),
    });
    frame();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Discard changes" }));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Discard changes" }),
    );
    expect(await screen.findByText("The changes were not discarded.")).toBeTruthy();
    expect(screen.queryByText(/no published version/u)).toBeNull();
  });

  it("says the discard is still in progress when the command does not answer in time [FR-VER-003]", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    stub({
      ...state(3, 2),
      [`POST ${DOCUMENT}/discard-changes`]: () =>
        json({ id: "c6", kind: "discard", state: "pending", version: null, reason: null }, 202),
      [`GET ${DOCUMENT}/commands/c6`]: () =>
        json({ id: "c6", kind: "discard", state: "pending", version: null, reason: null }),
    });
    frame();
    const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
    await user.click(await screen.findByRole("button", { name: "Discard changes" }));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Discard changes" }),
    );
    await vi.advanceTimersByTimeAsync(31_000);
    expect(await screen.findByText(/discard is still in progress/u)).toBeTruthy();
    expect(screen.queryByText(/no published version/u)).toBeNull();
  });

  it("shows Unpublished changes when the server says Published but edits are unsaved or kept offline [FR-VER-003]", async () => {
    stub(state(3, 0));
    frame({ status: { ...SETTLED, saved: false, connection: "offline" } });
    expect(await screen.findByText("Unpublished changes")).toBeTruthy();
    cleanup();
    const store = {
      unsentChanges: () => new Uint8Array([1]),
      observe: () => () => undefined,
    } as unknown as DocumentStore;
    frame({ store });
    expect(await screen.findByText("Unpublished changes")).toBeTruthy();
  });

  it("reads the state again two seconds after the last change, whatever re-renders in between [FR-VER-003]", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let changes = 0;
    stub({
      ...state(3, 0),
      [`GET ${DOCUMENT}/versions/3/diff`]: () =>
        json({
          changes: Array.from({ length: changes }, (_, at) => ({
            path: `t${String(at)}`,
            change: "changed",
          })),
        }),
    });
    let notify: () => void = () => undefined;
    const store = {
      unsentChanges: () => null,
      observe: (listener: () => void) => {
        notify = listener;
        return () => undefined;
      },
    } as unknown as DocumentStore;
    frame({ store });
    const bar = () => within(screen.getByRole("group", { name: "Document" }));
    await waitFor(() => {
      expect(bar().getByText("Published")).toBeTruthy();
    });
    changes = 1;
    notify();
    await vi.advanceTimersByTimeAsync(1000);
    notify();
    await vi.advanceTimersByTimeAsync(1000);
    expect(bar().queryByText("Unpublished changes")).toBeNull();
    await vi.advanceTimersByTimeAsync(1100);
    await waitFor(() => {
      expect(bar().getByText("Unpublished changes")).toBeTruthy();
    });
  });

  it("says that nothing is published when there is no version to return to [FR-VER-003]", async () => {
    stub({
      ...state(3, 2),
      [`POST ${DOCUMENT}/discard-changes`]: () => problem(404, "not_found"),
    });
    frame();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Discard changes" }));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Discard changes" }),
    );
    expect(await screen.findByText(/no published version to return to/u)).toBeTruthy();
  });
});

describe("accessibility", () => {
  it("has no automatic violation, in both themes, with the history, a version and a dialog open [NFR-USE-002] [FR-VER-001]", async () => {
    stub({
      [`POST ${DOCUMENT}/validate`]: () =>
        json({ problems: [{ path: "title", code: "too_long" }] }),
    });
    const view = frame();
    const user = await openHistory();
    await user.click(await screen.findByRole("button", { name: /Before the review/u }));
    await user.click(await screen.findByRole("button", { name: "Compare with current" }));
    await screen.findByText("Only in this version");
    await user.click(screen.getByRole("button", { name: "Publish" }));
    await screen.findByRole("dialog");
    for (const theme of ["light", "dark"]) {
      document.documentElement.dataset.theme = theme;
      expect(await axe(view.baseElement), theme).toEqual([]);
    }
  });
});
