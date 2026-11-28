// SPDX-License-Identifier: AGPL-3.0-or-later
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";

import { browser, newServer, seedOf, setSeed } from "./fixtures.js";
import { InvalidChange, ReadOnly } from "./store.js";

async function settle(): Promise<void> {
  await vi.advanceTimersByTimeAsync(0);
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("the session of realtime.md", () => {
  it("authenticates, reads ready, exchanges the steps and is saved after the acknowledgement [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    expect(server.texts[0]).toMatchObject({ type: "auth", token: "token-write" });
    expect(ada.store.status).toMatchObject({ connection: "connected", access: "write" });
    expect(ada.store.read(["title"])).toBe("");
    server.acknowledging = false;
    setSeed(ada.store, 3);
    expect(ada.store.status.saved).toBe(false);
    expect(ada.store.unsentChanges()).not.toBeNull();
    server.send(
      [...server.peers][0] as Parameters<typeof server.send>[0],
      '{"type":"ack","seq":1}',
    );
    await settle();
    expect(server.doc.getMap("content").get("settings")).toBeInstanceOf(Y.Map);
    expect((server.doc.getMap("content").get("settings") as Y.Map<unknown>).get("seed")).toBe(3);
    expect(ada.store.status.saved).toBe(true);
    expect(ada.store.unsentChanges()).toBeNull();
    ada.store.close();
    expect(ada.store.status.connection).toBe("closed");
  });

  it("sends a fresh token before the first one expires [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    await vi.advanceTimersByTimeAsync(5 * 60_000 - 40_000);
    expect(server.texts.filter((text) => text.type === "refresh")).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(server.texts.filter((text) => text.type === "refresh")).toHaveLength(1);
    ada.store.close();
  });

  it("opens a viewer's connection as read-only and refuses its changes [FR-COLLAB-006]", async () => {
    const server = newServer();
    const carol = browser(server, "u-carol");
    carol.access = "read";
    await carol.store.start();
    await settle();
    expect(carol.store.status).toMatchObject({ access: "read", readOnly: true });
    expect(() => {
      setSeed(carol.store, 1);
    }).toThrow(ReadOnly);
    expect(() => {
      carol.store.undo();
    }).toThrow(ReadOnly);
    expect(() => {
      carol.store.redo();
    }).toThrow(ReadOnly);
    carol.store.close();
  });

  it("reloads on migrate and ignores what is not a control message [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    const peer = [...server.peers][0] as Parameters<typeof server.send>[0];
    server.send(peer, "not json");
    server.send(
      peer,
      JSON.stringify({ type: "version", number: 2, kind: "named", author_id: "x" }),
    );
    server.send(peer, new Uint8Array([9, 9, 9]));
    server.send(peer, JSON.stringify({ type: "migrate", schema_version: 9 }));
    expect(ada.store.status.reason).toBe("reload_required");
    ada.store.close();
  });
});

describe("close codes", () => {
  it("renews the token and reconnects at once after 4401 [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    server.close(4401);
    await settle();
    expect(server.texts.filter((text) => text.type === "auth")).toHaveLength(2);
    expect(ada.store.status.connection).toBe("connected");
    ada.store.close();
  });

  it("reconnects with back-off after a server fault, and is offline after three failures [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    server.cut();
    await settle();
    expect(ada.store.status.connection).toBe("reconnecting");
    await vi.advanceTimersByTimeAsync(500);
    expect(ada.store.status.connection).toBe("reconnecting");
    await vi.advanceTimersByTimeAsync(1000);
    expect(ada.store.status.connection).toBe("offline");
    server.restore();
    await vi.advanceTimersByTimeAsync(2000);
    expect(ada.store.status.connection).toBe("connected");
    ada.store.close();
  });

  it("shows offline when the browser says so, and retries at once when it is online again [FR-COLLAB-006]", async () => {
    const server = newServer();
    let online = true;
    const ada = browser(server, "u-ada", { online: () => online });
    await ada.store.start();
    await settle();
    online = false;
    server.close(4500);
    await settle();
    expect(ada.store.status.connection).toBe("offline");
    online = true;
    ada.store.retryNow();
    await settle();
    expect(ada.store.status.connection).toBe("connected");
    ada.store.retryNow();
    ada.store.close();
    ada.store.retryNow();
  });

  it("stops and says the document is gone after 4404 [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    server.close(4404);
    await settle();
    expect(ada.store.status).toMatchObject({ connection: "closed", reason: "not_found" });
    await vi.advanceTimersByTimeAsync(60_000);
    expect(server.texts.filter((text) => text.type === "auth")).toHaveLength(1);
  });

  it("discards local state and resynchronises after a rejected update [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    const before = ada.store.doc;
    server.refuseNext = { reason: "out_of_range", path: "settings/seed" };
    setSeed(ada.store, 4);
    await settle();
    expect(ada.store.status.epoch).toBe(1);
    expect(ada.store.doc).not.toBe(before);
    expect(ada.store.unsentChanges()).toBeNull();
    await vi.advanceTimersByTimeAsync(1000);
    await ada.store.flushed();
    expect(ada.storage.records.get("u-ada/d1")?.unsent).toEqual({});
    expect(ada.store.status.connection).toBe("connected");
    expect(seedOf(ada.store)).toBeUndefined();
    ada.store.close();
  });

  it("keeps the unsent changes after a bare 4413 and reconnects [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    server.acknowledging = false;
    setSeed(ada.store, 5);
    server.close(4413);
    await settle();
    expect(ada.store.status).toMatchObject({ epoch: 0, discarded: null, saved: false });
    expect(ada.store.unsentChanges()).not.toBeNull();
    server.acknowledging = true;
    await vi.advanceTimersByTimeAsync(1000);
    expect(ada.store.status).toMatchObject({ connection: "connected", saved: true });
    expect((server.doc.getMap("content").get("settings") as Y.Map<unknown>).get("seed")).toBe(5);
    ada.store.close();
  });

  it("discards, says so, and waits for the server's state after a bare 4409 [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    server.acknowledging = false;
    setSeed(ada.store, 5);
    server.close(4409);
    await settle();
    expect(ada.store.status).toMatchObject({ epoch: 1, discarded: "conflict", readOnly: true });
    expect(() => {
      setSeed(ada.store, 1);
    }).toThrow(ReadOnly);
    await vi.advanceTimersByTimeAsync(1000);
    expect(ada.store.status.readOnly).toBe(false);
    ada.store.dismissDiscarded();
    expect(ada.store.status.discarded).toBeNull();
    ada.store.close();
  });

  it("reports changes thrown away by a reject [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    server.refuseNext = { reason: "out_of_range", path: "settings/seed" };
    setSeed(ada.store, 4);
    await settle();
    expect(ada.store.status.discarded).toBe("rejected");
    ada.store.close();
  });
});

describe("a change the core refuses", () => {
  it("is refused before it is applied or sent [FR-COLLAB-003]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    setSeed(ada.store, 1);
    await settle();
    const sent = ada.store.doc.store.clients.size;
    expect(() => {
      setSeed(ada.store, -5);
    }).toThrow(InvalidChange);
    try {
      setSeed(ada.store, -5);
    } catch (error) {
      expect((error as InvalidChange).problem).toMatchObject({
        code: "out_of_range",
        node: "settings/seed",
      });
      expect((error as Error).message).toBe("out_of_range at settings/seed");
    }
    await settle();
    expect(seedOf(ada.store)).toBe(1);
    expect(ada.store.unsentChanges()).toBeNull();
    expect((server.doc.getMap("content").get("settings") as Y.Map<unknown>).get("seed")).toBe(1);
    expect(ada.store.doc.store.clients.size).toBeLessThanOrEqual(sent + 1);
    expect(ada.store.status.epoch).toBe(2);
    setSeed(ada.store, 2);
    await settle();
    expect((server.doc.getMap("content").get("settings") as Y.Map<unknown>).get("seed")).toBe(2);
    ada.store.close();
  });

  it("does nothing when the change changes nothing [FR-COLLAB-003]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    ada.store.transact(() => undefined);
    expect(ada.store.status.saved).toBe(true);
    ada.store.close();
  });
});

describe("typed access", () => {
  it("reads nodes by path and tells observers of every change [FR-COLLAB-003]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    const seen = vi.fn();
    const stop = ada.store.observe(seen);
    ada.store.transact((content) => {
      (content.get("title") as Y.Text).insert(0, "Plan");
    });
    expect(seen).toHaveBeenCalled();
    expect(ada.store.read(["title"])).toBe("Plan");
    expect(ada.store.read(["items", "order"])).toEqual([]);
    expect(ada.store.read(["title", "x"])).toBeUndefined();
    expect(ada.store.read()).toMatchObject({ title: "Plan" });
    stop();
    seen.mockClear();
    setSeed(ada.store, 2);
    expect(seen).not.toHaveBeenCalled();
    const status = vi.fn();
    const unsubscribe = ada.store.subscribe(status);
    ada.store.close();
    expect(status).toHaveBeenCalled();
    unsubscribe();
  });
});
