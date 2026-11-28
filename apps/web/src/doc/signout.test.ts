// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
import { afterEach, expect, it, vi } from "vitest";

const { goTo, setSession } = vi.hoisted(() => ({ goTo: vi.fn(), setSession: vi.fn() }));
vi.mock("../data/session.js", () => ({ goTo, setSession }));

import { signOut } from "../data/profile.js";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

it("clears the browser's copies of documents when the user signs out [FR-COLLAB-006]", async () => {
  const rows = new Map<string, unknown>([["ada/d1", {}]]);
  const request = (result: unknown) => {
    const found = { result, error: null } as unknown as IDBRequest;
    queueMicrotask(() => {
      found.onsuccess?.(new Event("success"));
    });
    return found;
  };
  const store = {
    clear: () => {
      rows.clear();
      return request(undefined);
    },
  };
  vi.stubGlobal("indexedDB", {
    open: () => {
      const opening = {
        result: { transaction: () => ({ objectStore: () => store }) },
      } as unknown as IDBOpenDBRequest;
      queueMicrotask(() => {
        opening.onsuccess?.(new Event("success"));
      });
      return opening;
    },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(Response.json({ location: "/signed-out" }))),
  );
  await signOut();
  expect(rows.size).toBe(0);
  expect(setSession).toHaveBeenCalledWith("signedOut");
  expect(goTo).toHaveBeenCalledWith("/signed-out");
});

it("signs out even when the copies cannot be cleared [FR-COLLAB-006]", async () => {
  vi.stubGlobal("indexedDB", {
    open: () => {
      throw new Error("blocked");
    },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(Response.json({ location: "/signed-out" }))),
  );
  await signOut();
  expect(goTo).toHaveBeenCalledWith("/signed-out");
});
