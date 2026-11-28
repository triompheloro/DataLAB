// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";

import { clearDocumentCopies, indexedDbStorage, memoryStorage, recordKey } from "./storage.js";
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
    clear: () => {
      rows.clear();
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
  const value = {
    state: new Uint8Array([1, 2]),
    unsent: { tab: new Uint8Array([3]) },
  };

  it("reads, writes and removes a record in IndexedDB in one transaction each [FR-COLLAB-006]", async () => {
    const storage = indexedDbStorage(fakeFactory());
    expect(await storage.update("u/d1", () => null)).toBeNull();
    expect(await storage.update("u/d1", () => value)).toEqual(value);
    const seen: unknown[] = [];
    await storage.update("u/d1", (current) => {
      seen.push(current);
      return null;
    });
    expect(seen).toEqual([value]);
    await storage.remove("u/d1");
    await storage.update("u/d1", (current) => {
      seen.push(current);
      return null;
    });
    expect(seen[1]).toBeNull();
  });

  it("clears every record, of every user [FR-COLLAB-006]", async () => {
    const factory = fakeFactory();
    const storage = indexedDbStorage(factory);
    await storage.update("ada/d1", () => value);
    await storage.update("bob/d2", () => value);
    await storage.clear();
    expect(await storage.update("ada/d1", () => null)).toBeNull();
    const seen: unknown[] = [];
    await storage.update("bob/d2", (current) => {
      seen.push(current);
      return null;
    });
    expect(seen).toEqual([null]);
  });

  it("reports a request that fails, and a change that throws [FR-COLLAB-006]", async () => {
    const storage = indexedDbStorage(fakeFactory("get"));
    await expect(storage.update("u/d1", () => null)).rejects.toThrow("read");
    const working = indexedDbStorage(fakeFactory());
    await expect(
      working.update("u/d1", () => {
        throw new Error("the change failed");
      }),
    ).rejects.toThrow("the change failed");
    await expect(
      working.update("u/d1", () => {
        throw new TypeError("odd");
      }),
    ).rejects.toThrow("odd");
  });

  it("keeps and clears records in memory for tests [FR-COLLAB-006]", async () => {
    const storage = memoryStorage();
    expect(await storage.update("u/d1", () => value)).toEqual(value);
    expect(await storage.update("u/d1", () => null)).toBeNull();
    expect(storage.records.get("u/d1")).toEqual(value);
    await storage.remove("u/d1");
    await storage.update("u/d2", () => value);
    await storage.clear();
    expect(storage.records.size).toBe(0);
  });

  it("keys a record by user and document [FR-COLLAB-006]", () => {
    expect(recordKey("ada", "d1")).toBe("ada/d1");
  });

  it("clears the browser's copies at sign-out, and has none to clear without IndexedDB [FR-COLLAB-006]", async () => {
    await clearDocumentCopies();
    const factory = fakeFactory();
    vi.stubGlobal("indexedDB", factory);
    try {
      await indexedDbStorage(factory).update("ada/d1", () => value);
      await clearDocumentCopies();
      expect(await indexedDbStorage(factory).update("ada/d1", () => null)).toBeNull();
      const seen: unknown[] = [];
      await indexedDbStorage(factory).update("ada/d1", (current) => {
        seen.push(current);
        return null;
      });
      expect(seen).toEqual([null]);
    } finally {
      vi.unstubAllGlobals();
    }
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
