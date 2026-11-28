// SPDX-License-Identifier: AGPL-3.0-or-later
// Round 1 of the review of PR #167: what the store must do on a reconnection, on a refused
// change, on limits, with several tabs and several users, and what the fake service enforces.
import * as encoding from "lib0/encoding";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";

import { browser, coreValidate, newServer, seedOf, setSeed } from "./fixtures.js";
import * as frames from "./frames.js";
import { memoryStorage } from "./storage.js";
import {
  InvalidChange,
  MAX_MESSAGE_BYTES,
  MAX_PRESENCE_BYTES,
  type Problem,
  type Token,
} from "./store.js";
import type { FakeServer } from "./testing.js";
import type { Transport } from "./transport.js";

async function settle(): Promise<void> {
  await vi.advanceTimersByTimeAsync(0);
}

function seedOnServer(server: FakeServer): unknown {
  return (server.doc.getMap("content").get("settings") as Y.Map<unknown>).get("seed");
}

const REFUSED: Problem = { code: "out_of_range", node: "settings/seed", limit: null };

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("a reconnection after 4401", () => {
  it("is not connected and sends nothing between connect and ready, not even presence [FR-COLLAB-004]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    server.holdAuth = true;
    server.close(4401);
    expect(ada.store.status.connection).toBe("reconnecting");
    await settle();
    // The socket is open and its `auth` is sent, but the service has not answered `ready`.
    ada.store.setPresence({ view: { tab: "t_1" } });
    ada.store.activity();
    await vi.advanceTimersByTimeAsync(20_000);
    expect(ada.store.status.connection).toBe("reconnecting");
    expect(server.closes).toEqual([]);
    server.release();
    await settle();
    expect(ada.store.status.connection).toBe("connected");
    expect(server.closes).toEqual([]);
    ada.store.close();
  });

  it("backs off when the service refuses the token before ready [FR-COLLAB-006]", async () => {
    const server = newServer();
    server.refuseAuth = 2;
    const ada = browser(server, "u-ada");
    await ada.store.start();
    const auths = () => server.texts.filter((text) => text.type === "auth").length;
    await settle();
    expect(auths()).toBe(1);
    await vi.advanceTimersByTimeAsync(400);
    expect(auths()).toBe(1);
    await vi.advanceTimersByTimeAsync(200);
    expect(auths()).toBe(2);
    await vi.advanceTimersByTimeAsync(800);
    expect(auths()).toBe(2);
    await vi.advanceTimersByTimeAsync(200);
    expect(auths()).toBe(3);
    expect(ada.store.status.connection).toBe("connected");
    ada.store.close();
  });
});

describe("a validator that cannot judge", () => {
  it("rolls the change back and sends nothing [FR-COLLAB-003]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada", {
      validate: () => {
        throw new Error("the core cannot read this document");
      },
    });
    await ada.store.start();
    await settle();
    let caught: unknown;
    try {
      setSeed(ada.store, 3);
    } catch (error) {
      caught = error;
    }
    expect(caught).toBeInstanceOf(InvalidChange);
    expect((caught as InvalidChange).problem.code).toBe("unchecked");
    expect(seedOf(ada.store)).toBeUndefined();
    expect(ada.store.unsentChanges()).toBeNull();
    await settle();
    expect(seedOnServer(server)).toBeUndefined();
    ada.store.close();
  });

  it("reports the core's own refusal when it throws one [FR-COLLAB-003]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada", {
      validate: () => {
        throw Object.assign(new Error("refused"), { problem: REFUSED });
      },
    });
    await ada.store.start();
    await settle();
    expect(() => {
      setSeed(ada.store, 3);
    }).toThrow(InvalidChange);
    ada.store.close();
  });
});

describe("undo, redo and writes through the document are checked", () => {
  it("rolls back an undo that the core refuses [FR-COLLAB-005]", async () => {
    const server = newServer();
    let refuse = false;
    const ada = browser(server, "u-ada", {
      validate: (state, update) => (refuse ? REFUSED : coreValidate(state, update)),
    });
    await ada.store.start();
    await settle();
    setSeed(ada.store, 1);
    await settle();
    refuse = true;
    expect(() => {
      ada.store.undo();
    }).toThrow(InvalidChange);
    expect(seedOf(ada.store)).toBe(1);
    expect(ada.store.unsentChanges()).toBeNull();
    await settle();
    expect(seedOnServer(server)).toBe(1);
    refuse = false;
    setSeed(ada.store, 2);
    await vi.advanceTimersByTimeAsync(600);
    refuse = true;
    expect(() => {
      ada.store.undo();
      ada.store.redo();
    }).toThrow(InvalidChange);
    ada.store.close();
  });

  it("checks a write made through `doc` with another origin and throws it away [FR-COLLAB-003]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    ada.store.doc.transact(() => {
      (ada.store.doc.getMap("content").get("settings") as Y.Map<unknown>).set("seed", -5);
    }, "binding");
    await settle();
    expect(ada.store.status.discarded).toBe("invalid");
    expect(seedOf(ada.store)).toBeUndefined();
    expect(seedOnServer(server)).toBeUndefined();
    expect(ada.store.unsentChanges()).toBeNull();
    ada.store.close();
  });
});

describe("limits", () => {
  it("refuses a local update over 1 MB, like an invalid change [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada", { validate: () => null });
    await ada.store.start();
    await settle();
    let caught: unknown;
    try {
      ada.store.transact((content) => {
        const text = new Y.Text();
        content.set("blob", text);
        text.insert(0, "x".repeat(MAX_MESSAGE_BYTES + 10));
      });
    } catch (error) {
      caught = error;
    }
    expect((caught as InvalidChange).problem).toMatchObject({ code: "too_large" });
    expect(ada.store.read(["blob"])).toBeUndefined();
    expect(server.closes).toEqual([]);
    ada.store.close();
  });

  it("does not send a presence state over 4 KiB [FR-COLLAB-004]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    const bob = browser(server, "u-bob");
    await ada.store.start();
    await bob.store.start();
    await settle();
    ada.store.setPresence({ view: { tab: "t_1" } });
    ada.store.setPresence({ editing: { note: "x".repeat(MAX_PRESENCE_BYTES) } });
    await settle();
    expect(server.closes).toEqual([]);
    expect(bob.store.people().map((person) => person.view)).toEqual([{ tab: "t_1" }]);
    expect(bob.store.people()[0]?.editing).toBeUndefined();
    ada.store.close();
    bob.store.close();
  });

  it("does not send a step 2 over 1 MB: read-only, changes kept, no loop [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada", { validate: () => null });
    await ada.store.start();
    await settle();
    server.cut();
    await settle();
    for (const name of ["a", "b", "c"]) {
      ada.store.transact((content) => {
        const text = new Y.Text();
        content.set(name, text);
        text.insert(0, "x".repeat(500_000));
      });
    }
    server.restore();
    await vi.advanceTimersByTimeAsync(40_000);
    expect(ada.store.status).toMatchObject({
      connection: "connected",
      readOnly: true,
      reason: "too_large",
      saved: false,
    });
    expect(ada.store.unsentChanges()).not.toBeNull();
    expect(server.closes).toEqual([]);
    expect(server.texts.filter((text) => text.type === "auth")).toHaveLength(2);
    expect(String(ada.store.read(["a"])).length).toBe(500_000);
    ada.store.close();
  });
});

describe("several tabs and several users", () => {
  it("keeps both tabs' offline changes when both save and close [FR-COLLAB-006]", async () => {
    const server = newServer();
    const storage = memoryStorage();
    const first = browser(server, "u-ada", { storage });
    const second = browser(server, "u-ada", { storage });
    await first.store.start();
    await second.store.start();
    await settle();
    server.cut();
    await settle();
    setSeed(first.store, 41);
    second.store.transact((content) => {
      (content.get("title") as Y.Text).insert(0, "Two");
    });
    await first.store.flushed();
    await second.store.flushed();
    first.store.close();
    second.store.close();

    const reopened = browser(server, "u-ada", { storage });
    await reopened.store.start();
    expect(seedOf(reopened.store)).toBe(41);
    expect(reopened.store.read(["title"])).toBe("Two");
    expect(reopened.store.unsentChanges()).not.toBeNull();
    server.restore();
    await vi.advanceTimersByTimeAsync(40_000);
    expect(seedOnServer(server)).toBe(41);
    expect((server.doc.getMap("content").get("title") as Y.Text).toJSON()).toBe("Two");
    reopened.store.close();
  });

  it("never gives one user another's copy of a document [FR-COLLAB-006]", async () => {
    const server = newServer();
    const storage = memoryStorage();
    const ada = browser(server, "u-ada", { storage });
    await ada.store.start();
    await settle();
    server.cut();
    await settle();
    setSeed(ada.store, 51);
    await ada.store.flushed();
    ada.store.close();
    expect([...storage.records.keys()]).toEqual(["u-ada/d1"]);

    const bob = browser(server, "u-bob", { storage });
    await bob.store.start();
    expect(seedOf(bob.store)).toBeUndefined();
    expect(bob.store.unsentChanges()).toBeNull();
    bob.store.close();
  });
});

describe("the token renewal", () => {
  it("is not finished on a newer connection [FR-COLLAB-006]", async () => {
    const server = newServer();
    let calls = 0;
    let finish: ((token: Token) => void) | undefined;
    const ada = browser(server, "u-ada", {
      tokens: () => {
        calls += 1;
        if (calls === 2) {
          return new Promise<Token>((resolve) => {
            finish = resolve;
          });
        }
        return Promise.resolve({ token: `t${String(calls)}`, expiresAt: Date.now() + 300_000 });
      },
    });
    await ada.store.start();
    await settle();
    await vi.advanceTimersByTimeAsync(271_000);
    expect(calls).toBe(2);
    server.close(4500);
    await vi.advanceTimersByTimeAsync(1000);
    expect(ada.store.status.connection).toBe("connected");
    finish?.({ token: "late", expiresAt: Date.now() + 300_000 });
    await settle();
    expect(server.texts.filter((text) => text.type === "refresh")).toEqual([]);
    ada.store.close();
  });

  it("follows the server's clock, not the browser's [FR-COLLAB-006]", async () => {
    const server = newServer();
    server.clockOffsetSeconds = 100;
    const ada = browser(server, "u-ada", {
      tokens: () => Promise.resolve({ token: "t", expiresAt: Date.now() + 100_000 + 300_000 }),
    });
    await ada.store.start();
    await settle();
    const refreshes = () => server.texts.filter((text) => text.type === "refresh").length;
    await vi.advanceTimersByTimeAsync(260_000);
    expect(refreshes()).toBe(0);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(refreshes()).toBe(1);
    ada.store.close();
  });
});

describe("what the fake service enforces, as dl-sync does", () => {
  function raw(server: FakeServer, user = "u-ada", access: "read" | "write" = "write") {
    const transport: Transport = server.connect(user, () => access)();
    return transport;
  }

  async function authenticated(server: FakeServer, access: "read" | "write" = "write") {
    const transport = raw(server, "u-ada", access);
    await settle();
    transport.send(JSON.stringify({ type: "auth", token: "t" }));
    return transport;
  }

  function awareness(...states: [number, string][]): Uint8Array {
    const body = encoding.createEncoder();
    encoding.writeVarUint(body, states.length);
    for (const [client, state] of states) {
      encoding.writeVarUint(body, client);
      encoding.writeVarUint(body, 1);
      encoding.writeVarString(body, state);
    }
    const frame = encoding.createEncoder();
    encoding.writeVarUint(frame, 0);
    encoding.writeVarUint(frame, 1);
    encoding.writeVarUint8Array(frame, encoding.toUint8Array(body));
    return encoding.toUint8Array(frame);
  }

  it("closes with 4400 a connection that does not authenticate first [FR-COLLAB-004]", async () => {
    const server = newServer();
    const transport = raw(server);
    await settle();
    transport.send(awareness([1, "{}"]));
    expect(server.closes).toEqual([4400]);
  });

  it("closes an awareness state over 4 KiB with 4413 and one with other keys with 4400 [FR-COLLAB-004]", async () => {
    const server = newServer();
    const first = await authenticated(server);
    first.send(awareness([1, JSON.stringify({ view: { note: "x".repeat(5000) } })]));
    const second = await authenticated(server);
    second.send(awareness([2, JSON.stringify({ name: "Mallory" })]));
    expect(server.closes).toEqual([4413, 4400]);
  });

  it("closes a ninth Yjs client id of a connection with 4400 [FR-COLLAB-004]", async () => {
    const server = newServer();
    const transport = await authenticated(server);
    for (let client = 1; client <= 8; client += 1) transport.send(awareness([client, "{}"]));
    expect(server.closes).toEqual([]);
    transport.send(awareness([9, "{}"]));
    expect(server.closes).toEqual([4400]);
  });

  it("closes a message over 1 MB with 4413 [FR-COLLAB-006]", async () => {
    const server = newServer();
    const transport = await authenticated(server);
    transport.send(new Uint8Array(MAX_MESSAGE_BYTES + 1));
    expect(server.closes).toEqual([4413]);
  });

  it("closes a read connection that sends a changing update with 4403, and a viewer's store sends none [FR-COLLAB-006]", async () => {
    const server = newServer();
    const transport = await authenticated(server, "read");
    const other = new Y.Doc();
    other.getMap("content").set("x", 1);
    transport.send(frames.update(Y.encodeStateAsUpdate(other)));
    expect(server.closes).toEqual([4403]);

    const carol = browser(server, "u-carol");
    carol.access = "read";
    await carol.store.start();
    await settle();
    carol.store.setPresence({ view: { tab: "t_1" } });
    await settle();
    const peer = [...server.peers].find((found) => found.user === "u-carol");
    const sent = (peer?.transport as unknown as { sent: Uint8Array[] }).sent
      .filter((message): message is Uint8Array => typeof message !== "string")
      .map((message) => frames.read(message).kind);
    expect(sent).not.toContain("step2");
    expect(sent).not.toContain("update");
    expect(server.closes).toEqual([4403]);
    carol.store.close();
  });
});

describe("the framed size", () => {
  it("counts the frame's header against the 1 MB limit [FR-COLLAB-006]", async () => {
    const server = newServer();
    // What the check judges: the frame the update goes out in, measured and not computed.
    const frameSizes: number[] = [];
    const updateSizes: number[] = [];
    const ada = browser(server, "u-ada", {
      validate: (_state, update) => {
        updateSizes.push(update.length);
        frameSizes.push(frames.update(update).length);
        return null;
      },
    });
    await ada.store.start();
    await settle();
    const insert = (name: string, length: number) => {
      ada.store.transact((content) => {
        const text = new Y.Text();
        content.set(name, text);
        text.insert(0, "x".repeat(length));
      });
    };
    // The update's overhead (client id, clock, key) is measured on this very document, with a
    // clock of the width it has at the boundary, so it does not depend on the random client id.
    insert("z", 1_000_000);
    insert("a", 1_000_000);
    const overhead = (updateSizes.at(-1) ?? 0) - 1_000_000;
    const header = (frameSizes.at(-1) ?? 0) - (updateSizes.at(-1) ?? 0);
    const fits = MAX_MESSAGE_BYTES - header - overhead;
    insert("b", fits);
    expect(frameSizes.at(-1)).toBeLessThanOrEqual(MAX_MESSAGE_BYTES);
    // One more byte of text is one more byte of frame, and is refused.
    expect(frameSizes.at(-1)).toBe(MAX_MESSAGE_BYTES);
    await settle();
    expect(server.closes).toEqual([]);
    let caught: unknown;
    try {
      insert("c", fits + 1);
    } catch (error) {
      caught = error;
    }
    expect((caught as InvalidChange).problem.code).toBe("too_large");
    expect(ada.store.status.reason).toBeNull();
    ada.store.close();
  });
});

describe("tabs and resets", () => {
  async function twoTabsOffline() {
    const server = newServer();
    const storage = memoryStorage();
    const a = browser(server, "u-ada", { storage });
    const b = browser(server, "u-ada", { storage });
    await a.store.start();
    await b.store.start();
    await settle();
    server.cut();
    await settle();
    return { server, storage, a, b };
  }

  it("keeps the offline tab's changes when the other tab is rejected [FR-COLLAB-006]", async () => {
    const { server, storage, a, b } = await twoTabsOffline();
    b.store.transact((content) => {
      (content.get("title") as Y.Text).insert(0, "Bee");
    });
    setSeed(a.store, 9);
    await a.store.flushed();
    await b.store.flushed();
    // The service is back; A is first, and refuses its change.
    server.restore();
    server.refuseNext = { reason: "out_of_range", path: "settings/seed" };
    b.store.close();
    await vi.advanceTimersByTimeAsync(40_000);
    expect(a.store.status.discarded).toBe("rejected");
    await a.store.flushed();
    const kept = storage.records.get("u-ada/d1");
    expect(Object.keys(kept?.unsent ?? {})).toHaveLength(1);
    a.store.close();

    const reopened = browser(server, "u-ada", { storage });
    await reopened.store.start();
    await vi.advanceTimersByTimeAsync(40_000);
    expect((server.doc.getMap("content").get("title") as Y.Text).toJSON()).toBe("Bee");
    expect(reopened.store.status.saved).toBe(true);
    await reopened.store.flushed();
    expect(Object.keys(storage.records.get("u-ada/d1")?.unsent ?? {})).toEqual([]);
    reopened.store.close();
  });

  it("leaves what a new tab adopted in place, even after its own reset [FR-COLLAB-006]", async () => {
    const { server, storage, a, b } = await twoTabsOffline();
    b.store.transact((content) => {
      (content.get("title") as Y.Text).insert(0, "Bee");
    });
    await b.store.flushed();
    a.store.close();
    b.store.close();
    const before = Object.keys(storage.records.get("u-ada/d1")?.unsent ?? {});
    expect(before).toHaveLength(1);

    const c = browser(server, "u-ada", { storage });
    await c.store.start();
    expect(c.store.status.saved).toBe(false);
    expect(Object.keys(storage.records.get("u-ada/d1")?.unsent ?? {})).toEqual(before);
    // C's own reset (the service is still down: a conflict closes nothing, so force one).
    server.restore();
    server.refuseNext = { reason: "out_of_range", path: "x" };
    c.store.transact((content) => {
      (content.get("title") as Y.Text).insert(0, "C");
    });
    await vi.advanceTimersByTimeAsync(0);
    await c.store.flushed();
    expect(c.store.status.discarded).toBe("rejected");
    expect(Object.keys(storage.records.get("u-ada/d1")?.unsent ?? {})).toEqual(before);
    c.store.close();
  });

  it("is saved again after a reset that left nothing unsent [FR-COLLAB-006]", async () => {
    const server = newServer();
    const ada = browser(server, "u-ada");
    await ada.store.start();
    await settle();
    server.acknowledging = false;
    setSeed(ada.store, 5);
    expect(ada.store.status.saved).toBe(false);
    server.close(4409);
    await settle();
    expect(ada.store.status.saved).toBe(true);
    ada.store.close();
  });
});
