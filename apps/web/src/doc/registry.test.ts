// SPDX-License-Identifier: AGPL-3.0-or-later
// The open stores are closed, and done writing, before sign-out clears the browser's copies
// (#166, decision 11; #168, round 2).
import { expect, it, vi } from "vitest";

import { closeOpenStores, track } from "./registry.js";
import { clearDocumentCopies } from "./storage.js";

function fake() {
  const order: string[] = [];
  const store = {
    status: { connection: "connected" },
    close: vi.fn(() => {
      order.push("close");
      store.status = { connection: "closed" };
    }),
    flushed: vi.fn(() => {
      order.push("flushed");
      return Promise.resolve();
    }),
  };
  return { store, order };
}

it("closes every open store and waits for its last write [FR-COLLAB-006]", async () => {
  const [first, second] = [fake(), fake()];
  track(first.store);
  track(second.store);
  await closeOpenStores();
  expect(first.order).toEqual(["close", "flushed"]);
  expect(second.order).toEqual(["close", "flushed"]);
});

it("forgets a store that was closed by its editor [FR-COLLAB-006]", async () => {
  const closed = fake();
  track(closed.store);
  closed.store.close();
  track(fake().store);
  await closeOpenStores();
  expect(closed.store.close).toHaveBeenCalledTimes(1);
});

it("closes the open stores before the copies are cleared at sign-out [FR-COLLAB-006]", async () => {
  const open = fake();
  track(open.store);
  await clearDocumentCopies();
  expect(open.store.close).toHaveBeenCalledOnce();
  expect(open.store.flushed).toHaveBeenCalledOnce();
});
