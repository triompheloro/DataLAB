// SPDX-License-Identifier: AGPL-3.0-or-later
// Two stores linked through a fake sync service: convergence, presence (FR-COLLAB-004), undo
// that stays the user's own (FR-COLLAB-005), offline editing, reopening and permission loss
// (FR-COLLAB-006). The end-to-end versions in two browsers are WP-M1-39's.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";

import { type Browser, browser, newServer, seedOf, setSeed } from "./fixtures.js";
import { IDLE_AFTER_MS, UNDO_GROUP_MS } from "./store.js";
import type { FakeServer } from "./testing.js";

async function settle(): Promise<void> {
  await vi.advanceTimersByTimeAsync(0);
}

function setTitle(store: Browser["store"], text: string): void {
  store.transact((content) => {
    (content.get("title") as Y.Text).insert(0, text);
  });
}

async function pair(): Promise<{ server: FakeServer; ada: Browser; bob: Browser }> {
  const server = newServer();
  const ada = browser(server, "u-ada");
  const bob = browser(server, "u-bob");
  await ada.store.start();
  await bob.store.start();
  await settle();
  return { server, ada, bob };
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("shared editing", () => {
  it("shows each person's changes to the other without reload [FR-COLLAB-004]", async () => {
    const { ada, bob } = await pair();
    setSeed(ada.store, 7);
    setTitle(bob.store, "Plan");
    await settle();
    for (const side of [ada, bob]) {
      expect(seedOf(side.store)).toBe(7);
      expect(side.store.read(["title"])).toBe("Plan");
    }
    ada.store.close();
    bob.store.close();
  });
});

describe("presence", () => {
  it("shows the other's selection, with the user and colour set by the server and the name from the directory [FR-COLLAB-004]", async () => {
    const { ada, bob } = await pair();
    const changed = vi.fn();
    bob.store.subscribePresence(changed);
    ada.store.setPresence({ selection: { kind: "cell", tab: "t_1", range: "B4:C9" } });
    await settle();
    const seen = bob.store.people();
    expect(seen).toHaveLength(1);
    expect(seen[0]).toMatchObject({
      userId: "u-ada",
      color: expect.stringMatching(/^presence-[1-8]$/u) as unknown,
      selection: { kind: "cell", tab: "t_1", range: "B4:C9" },
    });
    await settle();
    expect(bob.store.people()[0]?.name).toBe("Ada");
    expect(changed).toHaveBeenCalled();
    expect(ada.store.people().map((person) => person.userId)).toEqual(["u-bob"]);
    ada.store.close();
    bob.store.close();
  });

  it("removes a person who leaves [FR-COLLAB-004]", async () => {
    const { ada, bob } = await pair();
    ada.store.setPresence({ view: { tab: "t_1" } });
    await settle();
    expect(bob.store.people()).toHaveLength(1);
    ada.store.close();
    await settle();
    expect(bob.store.people()).toHaveLength(0);
    bob.store.close();
  });

  it("withdraws the user's presence when idle and publishes it again on activity [FR-COLLAB-004]", async () => {
    const { ada, bob } = await pair();
    ada.store.setPresence({ view: { tab: "t_1" } });
    await settle();
    expect(bob.store.people()).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(IDLE_AFTER_MS + 1000);
    expect(bob.store.people()).toHaveLength(0);
    ada.store.activity();
    await settle();
    expect(bob.store.people().map((person) => person.view)).toEqual([{ tab: "t_1" }]);
    ada.store.setPresence({ view: { tab: "t_2" } });
    await settle();
    expect(bob.store.people().map((person) => person.view)).toEqual([{ tab: "t_2" }]);
    ada.store.close();
    bob.store.close();
  });

  it("sends the state it has when it connects after others [FR-COLLAB-004]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    ada.store.setPresence({ editing: { element: "c_7ha2p0", field: "source" } });
    await settle();
    const bob = browser(server, "u-bob");
    await bob.store.start();
    await settle();
    expect(bob.store.people().map((person) => person.editing)).toEqual([
      { element: "c_7ha2p0", field: "source" },
    ]);
    ada.store.close();
    bob.store.close();
  });
});

describe("undo", () => {
  it("reverts only the local user's last change [FR-COLLAB-005]", async () => {
    const { ada, bob } = await pair();
    setSeed(ada.store, 1);
    await vi.advanceTimersByTimeAsync(UNDO_GROUP_MS + 1);
    setTitle(bob.store, "Bob");
    await settle();
    expect(ada.store.canUndo()).toBe(true);
    ada.store.undo();
    await settle();
    for (const side of [ada, bob]) {
      expect(seedOf(side.store)).toBeUndefined();
      expect(side.store.read(["title"])).toBe("Bob");
    }
    expect(bob.store.canUndo()).toBe(true);
    ada.store.redo();
    await settle();
    expect(seedOf(bob.store)).toBe(1);
    expect(bob.store.read(["title"])).toBe("Bob");
    ada.store.close();
    bob.store.close();
  });

  it("does not undo what others did, and has nothing to undo after only remote changes [FR-COLLAB-005]", async () => {
    const { ada, bob } = await pair();
    setSeed(bob.store, 9);
    await settle();
    expect(ada.store.canUndo()).toBe(false);
    expect(ada.store.canRedo()).toBe(false);
    ada.store.undo();
    expect(seedOf(ada.store)).toBe(9);
    ada.store.close();
    bob.store.close();
  });

  it("groups changes made within half a second and splits them after a pause or an explicit end [FR-COLLAB-005]", async () => {
    const { ada, bob } = await pair();
    setSeed(ada.store, 1);
    await vi.advanceTimersByTimeAsync(UNDO_GROUP_MS - 100);
    setSeed(ada.store, 2);
    ada.store.undo();
    expect(seedOf(ada.store)).toBeUndefined();
    setSeed(ada.store, 3);
    ada.store.endUndoStep();
    setSeed(ada.store, 4);
    ada.store.undo();
    expect(seedOf(ada.store)).toBe(3);
    await vi.advanceTimersByTimeAsync(UNDO_GROUP_MS + 1);
    setSeed(ada.store, 5);
    ada.store.undo();
    expect(seedOf(ada.store)).toBe(3);
    ada.store.close();
    bob.store.close();
  });
});

describe("offline", () => {
  it("keeps editing with the network cut, then merges on reconnection without loss [FR-COLLAB-006]", async () => {
    const { server, ada, bob } = await pair();
    server.cut();
    await settle();
    setSeed(ada.store, 11);
    setTitle(bob.store, "Offline");
    expect(ada.store.status.saved).toBe(false);
    expect(ada.store.unsentChanges()).not.toBeNull();
    await vi.advanceTimersByTimeAsync(3000);
    expect(ada.store.status.connection).toBe("offline");
    server.restore();
    await vi.advanceTimersByTimeAsync(40_000);
    for (const side of [ada, bob]) {
      expect(side.store.status).toMatchObject({ connection: "connected", saved: true });
      expect(seedOf(side.store)).toBe(11);
      expect(side.store.read(["title"])).toBe("Offline");
      expect(side.store.unsentChanges()).toBeNull();
    }
    ada.store.close();
    bob.store.close();
  });

  it("keeps unsent changes when the store is reopened, and sends them on reconnection [FR-COLLAB-006]", async () => {
    const server = newServer();
    const first = browser(server, "u-ada");
    await first.store.start();
    await settle();
    server.cut();
    await settle();
    setSeed(first.store, 21);
    await first.store.flushed();
    first.store.close();

    const reopened = browser(server, "u-ada", { storage: first.storage });
    await reopened.store.start();
    expect(seedOf(reopened.store)).toBe(21);
    expect(reopened.store.status.saved).toBe(false);
    expect(reopened.store.unsentChanges()).not.toBeNull();
    server.restore();
    await vi.advanceTimersByTimeAsync(40_000);
    expect(reopened.store.status).toMatchObject({ connection: "connected", saved: true });
    expect((server.doc.getMap("content").get("settings") as Y.Map<unknown>).get("seed")).toBe(21);
    reopened.store.close();
  });

  it("says when the browser's copy cannot be written, and when it can again [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    const update = ada.storage.update.bind(ada.storage);
    ada.storage.update = () => Promise.reject(new Error("full"));
    setSeed(ada.store, 1);
    await ada.store.flushed();
    expect(ada.store.status.storageFailed).toBe(true);
    ada.storage.update = update;
    setSeed(ada.store, 2);
    await ada.store.flushed();
    expect(ada.store.status.storageFailed).toBe(false);
    ada.store.close();
  });

  it("starts without the browser's copy when it cannot be read [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    ada.storage.update = () => Promise.reject(new Error("blocked"));
    await ada.store.start();
    expect(ada.store.status.storageFailed).toBe(true);
    await settle();
    expect(ada.store.status.connection).toBe("connected");
    await ada.store.start();
    ada.store.close();
  });
});

describe("permission lost", () => {
  async function offlineEdit(): Promise<{ server: FakeServer; ada: Browser }> {
    const { server, ada, bob } = await pair();
    bob.store.close();
    server.cut();
    await settle();
    setSeed(ada.store, 31);
    return { server, ada };
  }

  it("becomes read-only, keeps the unsent changes and reads the document again [FR-COLLAB-006]", async () => {
    const { server, ada } = await offlineEdit();
    ada.access = "read";
    ada.refused = ["write"];
    server.restore();
    await vi.advanceTimersByTimeAsync(40_000);
    expect(ada.store.status).toMatchObject({
      permissionLost: true,
      readOnly: true,
      access: "read",
      connection: "connected",
    });
    expect(() => {
      setSeed(ada.store, 1);
    }).toThrow();
    expect(seedOf(ada.store)).toBe(31);
    expect(ada.store.unsentChanges()).not.toBeNull();
    const copy = new Y.Doc();
    Y.applyUpdate(copy, Y.encodeStateAsUpdate(server.doc));
    Y.applyUpdate(copy, ada.store.unsentChanges() as Uint8Array);
    expect((copy.getMap("content").get("settings") as Y.Map<unknown>).get("seed")).toBe(31);
    expect((server.doc.getMap("content").get("settings") as Y.Map<unknown>).get("seed")).toBe(
      undefined,
    );
    ada.store.close();
  });

  it("follows a revocation message and a close with 4403 [FR-COLLAB-006]", async () => {
    const { server, ada, bob } = await pair();
    ada.access = "read";
    ada.refused = ["write"];
    server.send(
      [...server.peers][0] as Parameters<typeof server.send>[0],
      '{"type":"revoked","reason":"permission_lost"}',
    );
    await settle();
    expect(ada.store.status).toMatchObject({ permissionLost: true, readOnly: true });
    bob.access = "read";
    bob.refused = ["write"];
    server.close(4403);
    await settle();
    expect(bob.store.status).toMatchObject({ permissionLost: true, readOnly: true });
    ada.store.close();
    bob.store.close();
  });

  it("stops when even reading is refused, and when the renewal is refused [FR-COLLAB-006]", async () => {
    const { server, ada, bob } = await pair();
    ada.refused = ["write", "read"];
    server.close(4403);
    await settle();
    expect(ada.store.status).toMatchObject({ connection: "closed", permissionLost: true });
    bob.refused = ["write"];
    await vi.advanceTimersByTimeAsync(5 * 60_000 - 20_000);
    expect(bob.store.status.permissionLost).toBe(true);
    ada.store.close();
    bob.store.close();
  });

  it("keeps connecting after a token request fails for another reason [FR-COLLAB-006]", async () => {
    const server = newServer();
    let failing = true;
    const ada = browser(server, "u-ada", {
      tokens: (access) =>
        failing ? Promise.reject(new Error("network")) : server.tokens()(access),
    });
    await ada.store.start();
    await settle();
    expect(ada.store.status.connection).toBe("reconnecting");
    failing = false;
    await vi.advanceTimersByTimeAsync(1000);
    expect(ada.store.status.connection).toBe("connected");
    ada.store.close();
  });
});
