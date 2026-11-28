// SPDX-License-Identifier: AGPL-3.0-or-later
// Where a document's state is kept in the browser between sessions, so that changes made
// offline survive closing the browser (FR-COLLAB-006, collaboration.md "Offline and
// reconnection"). The store speaks to a small port; IndexedDB is its browser adapter. A record is
// merged, never overwritten, because several tabs may hold the same document (#166, decision 10),
// and it belongs to one user (decision 11): the key names both.
import { closeOpenStores } from "./registry.js";

/** What is kept: the whole state of the document, and the local changes the server lacks, by the
 * session (tab) that made them. */
export interface StoredState {
  readonly state: Uint8Array;
  readonly unsent: Readonly<Record<string, Uint8Array>>;
}

export interface StoragePort {
  /**
   * Reads the record under `key`, calls `change` with it (null when there is none) and writes
   * what it returns, in one transaction, so that two tabs never overwrite each other. A null
   * answer writes nothing; `undefined` deletes the record. Resolves to the record as written,
   * or null.
   */
  update(
    key: string,
    change: (current: StoredState | null) => StoredState | null | undefined,
  ): Promise<StoredState | null>;
  remove(key: string): Promise<void>;
  /** Removes every record, of every user and document (sign-out, T-NET-02). */
  clear(): Promise<void>;
}

/** The key of a record: the user and the document. */
export function recordKey(userId: string, documentId: string): string {
  return `${userId}/${documentId}`;
}

/** A port in memory, for tests and for browsers without IndexedDB. */
export function memoryStorage(): StoragePort & { readonly records: Map<string, StoredState> } {
  const records = new Map<string, StoredState>();
  return {
    records,
    update: (key, change) => {
      const next = change(records.get(key) ?? null);
      if (next === undefined) records.delete(key);
      else if (next !== null) records.set(key, next);
      return Promise.resolve(next ?? null);
    },
    remove: (key) => {
      records.delete(key);
      return Promise.resolve();
    },
    clear: () => {
      records.clear();
      return Promise.resolve();
    },
  };
}

const DATABASE = "datalab-documents";
const TABLE = "states";

function failure(request: { error: DOMException | null }): Error {
  return request.error ?? new Error("IndexedDB request failed");
}

function settled<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => {
      resolve(request.result);
    };
    request.onerror = () => {
      reject(failure(request));
    };
  });
}

function opened(factory: IDBFactory): Promise<IDBDatabase> {
  const request = factory.open(DATABASE, 1);
  request.onupgradeneeded = () => {
    request.result.createObjectStore(TABLE);
  };
  return settled(request);
}

/** The adapter over IndexedDB: one record per user and document, in one object store. */
export function indexedDbStorage(factory: IDBFactory = indexedDB): StoragePort {
  let database: Promise<IDBDatabase> | undefined;
  const table = async (): Promise<IDBObjectStore> => {
    database ??= opened(factory);
    return (await database).transaction(TABLE, "readwrite").objectStore(TABLE);
  };
  return {
    // The read and the write are requests of one transaction, issued without waiting for
    // anything else, so that no other tab's write falls between them.
    update: async (key, change) => {
      const store = await table();
      return new Promise((resolve, reject) => {
        const read = store.get(key);
        read.onerror = () => {
          reject(failure(read));
        };
        read.onsuccess = () => {
          let next: StoredState | null | undefined;
          try {
            next = change((read.result as StoredState | undefined) ?? null);
          } catch (error) {
            reject(error instanceof Error ? error : new Error("the change failed"));
            return;
          }
          if (next === undefined) {
            const removal = store.delete(key);
            removal.onsuccess = () => {
              resolve(null);
            };
            removal.onerror = () => {
              reject(failure(removal));
            };
            return;
          }
          if (next === null) {
            resolve(null);
            return;
          }
          const write = store.put(next, key);
          write.onsuccess = () => {
            resolve(next);
          };
          write.onerror = () => {
            reject(failure(write));
          };
        };
      });
    },
    remove: async (key) => {
      await settled((await table()).delete(key));
    },
    clear: async () => {
      await settled((await table()).clear());
    },
  };
}

/**
 * Removes every document copy of this browser: called when the user signs out, so that nothing
 * of their documents stays for the next person (T-NET-02). A browser without IndexedDB has none.
 */
export async function clearDocumentCopies(): Promise<void> {
  // The open stores first: one still open would write its record again after the clear.
  await closeOpenStores();
  if (typeof indexedDB === "undefined") return;
  await indexedDbStorage().clear();
}
