// SPDX-License-Identifier: AGPL-3.0-or-later
// Where a document's state is kept in the browser between sessions, so that changes made
// offline survive closing the browser (FR-COLLAB-006, collaboration.md "Offline and
// reconnection"). The store speaks to a small port; IndexedDB is its browser adapter.

/** What is kept: the whole state of the document, and the local changes the server lacks. */
export interface StoredState {
  readonly state: Uint8Array;
  readonly unsent: Uint8Array | null;
}

export interface StoragePort {
  load(documentId: string): Promise<StoredState | null>;
  save(documentId: string, value: StoredState): Promise<void>;
  remove(documentId: string): Promise<void>;
}

/** A port in memory, for tests and for browsers without IndexedDB. */
export function memoryStorage(): StoragePort & { readonly records: Map<string, StoredState> } {
  const records = new Map<string, StoredState>();
  return {
    records,
    load: (id) => Promise.resolve(records.get(id) ?? null),
    save: (id, value) => {
      records.set(id, value);
      return Promise.resolve();
    },
    remove: (id) => {
      records.delete(id);
      return Promise.resolve();
    },
  };
}

const DATABASE = "datalab-documents";
const TABLE = "states";

function settled<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => {
      resolve(request.result);
    };
    request.onerror = () => {
      reject(request.error ?? new Error("IndexedDB request failed"));
    };
  });
}

function opened(factory: IDBFactory): Promise<IDBDatabase> {
  const request = factory.open(DATABASE, 1);
  request.onupgradeneeded = () => request.result.createObjectStore(TABLE);
  return settled(request);
}

/** The adapter over IndexedDB: one record per document, in one object store. */
export function indexedDbStorage(factory: IDBFactory = indexedDB): StoragePort {
  let database: Promise<IDBDatabase> | undefined;
  const table = async (mode: IDBTransactionMode): Promise<IDBObjectStore> => {
    database ??= opened(factory);
    return (await database).transaction(TABLE, mode).objectStore(TABLE);
  };
  return {
    load: async (id) => {
      const found = (await settled((await table("readonly")).get(id))) as StoredState | undefined;
      return found ?? null;
    },
    save: async (id, value) => {
      await settled((await table("readwrite")).put(value, id));
    },
    remove: async (id) => {
      await settled((await table("readwrite")).delete(id));
    },
  };
}
