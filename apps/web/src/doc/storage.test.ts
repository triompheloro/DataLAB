// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";

import { indexedDbStorage, memoryStorage } from "./storage.js";
import { webSocketConnect } from "./transport.js";

/** Just enough of IndexedDB for the adapter: one database, one object store, requests that
 * answer asynchronously. */
function fakeFactory(failOn?: "get"): IDBFactory {
  const rows = new Map<string, unknown>();
  const request = <T>(result: T, error?: Error): IDBRequest<T> => {
    const found = { result, error: error ?? null } as unknown as IDBRequest<T>;
    queueMicrotask(() => {
      if (error) {
        found.onerror?.(new Event("error"));
      } else {
        found.onsuccess?.(new Event("success"));
      }
    });
    return found;
  };
  const store = {
    get: (key: string) =>
      failOn === "get" ? request(undefined, new Error("read")) : request(rows.get(key)),
    put: (value: unknown, key: string) => {
      rows.set(key, value);
      return request(key);
    },
    delete: (key: string) => {
      rows.delete(key);
      return request(undefined);
    },
  };
  const database = {
    createObjectStore: vi.fn(),
    transaction: () => ({ objectStore: () => store }),
  };
  return {
    open: () => {
      const opening = { result: database } as unknown as IDBOpenDBRequest;
      queueMicrotask(() => {
        opening.onupgradeneeded?.(new Event("upgradeneeded") as IDBVersionChangeEvent);
        opening.onsuccess?.(new Event("success"));
      });
      return opening;
    },
  } as unknown as IDBFactory;
}

describe("the browser's copy of a document", () => {
  it("keeps, reads and removes a record in IndexedDB [FR-COLLAB-006]", async () => {
    const storage = indexedDbStorage(fakeFactory());
    expect(await storage.load("d1")).toBeNull();
    const value = { state: new Uint8Array([1, 2]), unsent: new Uint8Array([3]) };
    await storage.save("d1", value);
    expect(await storage.load("d1")).toEqual(value);
    await storage.remove("d1");
    expect(await storage.load("d1")).toBeNull();
  });

  it("reports a request that fails [FR-COLLAB-006]", async () => {
    const storage = indexedDbStorage(fakeFactory("get"));
    await expect(storage.load("d1")).rejects.toThrow("read");
  });

  it("keeps a record in memory for tests [FR-COLLAB-006]", async () => {
    const storage = memoryStorage();
    await storage.save("d1", { state: new Uint8Array([1]), unsent: null });
    expect((await storage.load("d1"))?.state).toEqual(new Uint8Array([1]));
    await storage.remove("d1");
    expect(await storage.load("d1")).toBeNull();
  });
});

class FakeSocket {
  static last: FakeSocket;
  binaryType = "";
  readonly sent: unknown[] = [];
  closedWith: number | undefined;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  constructor(readonly address: string) {
    FakeSocket.last = this;
  }
  send(message: unknown): void {
    this.sent.push(message);
  }
  close(code?: number): void {
    this.closedWith = code;
  }
}

describe("the WebSocket transport", () => {
  it("opens the document's channel on the page's origin and relays frames and the close code [FR-COLLAB-006]", () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    try {
      const transport = webSocketConnect("d1", {
        protocol: "https:",
        host: "datalab.test",
      } as Location)();
      expect(FakeSocket.last.address).toBe("wss://datalab.test/sync/v1/d1");
      expect(FakeSocket.last.binaryType).toBe("arraybuffer");
      const opened = vi.fn();
      const received = vi.fn();
      const closed = vi.fn();
      transport.onOpen = opened;
      transport.onMessage = received;
      transport.onClose = closed;
      FakeSocket.last.onopen?.();
      FakeSocket.last.onmessage?.({ data: "text" });
      FakeSocket.last.onmessage?.({ data: new Uint8Array([5]).buffer });
      FakeSocket.last.onclose?.({ code: 4403 });
      FakeSocket.last.onclose?.({ code: 0 });
      transport.send("a");
      transport.send(new Uint8Array([7]));
      transport.close(4000);
      expect(opened).toHaveBeenCalled();
      expect(received).toHaveBeenNthCalledWith(1, "text");
      expect(received).toHaveBeenNthCalledWith(2, new Uint8Array([5]));
      expect(closed).toHaveBeenNthCalledWith(1, 4403);
      expect(closed).toHaveBeenNthCalledWith(2, 1006);
      expect(FakeSocket.last.sent).toEqual(["a", new Uint8Array([7])]);
      expect(FakeSocket.last.closedWith).toBe(4000);
      const clear = webSocketConnect("d2", { protocol: "http:", host: "h" } as Location)();
      expect(FakeSocket.last.address).toBe("ws://h/sync/v1/d2");
      clear.close();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
