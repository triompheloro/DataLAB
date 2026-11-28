// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared set-up of the document store's tests: the document core loaded from its build, a
// `scratch` document, and stores wired to a `FakeServer`.
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { create, initialiseSync, validate } from "@datalab/core-wasm";
import type * as Y from "yjs";

import { memoryStorage } from "./storage.js";
import { type Access, DocumentStore, type StoreOptions, TokenRefused } from "./store.js";
import { FakeServer } from "./testing.js";

const ROOT = join(import.meta.dirname, "..", "..", "..", "..");

let loaded = false;
export function loadCore(): void {
  if (!loaded) {
    initialiseSync(readFileSync(join(ROOT, "target", "core-wasm", "pkg", "core_bg.wasm")));
    loaded = true;
  }
}

export function newServer(): FakeServer {
  loadCore();
  return new FakeServer(create("scratch", 1n));
}

export const coreValidate: StoreOptions["validate"] = (state, update) =>
  validate("scratch", { root: state, blocks: [] }, update);

export interface Browser {
  readonly store: DocumentStore;
  readonly storage: ReturnType<typeof memoryStorage>;
  access: Access;
  refused: Access[];
}

/** A store of `user` on `server`; `access` is what the API grants, changeable by the test. */
export function browser(
  server: FakeServer,
  user: string,
  options: Partial<StoreOptions> & { storage?: ReturnType<typeof memoryStorage> } = {},
): Browser {
  const storage = options.storage ?? memoryStorage();
  const granted: Browser = { access: "write", refused: [] } as unknown as Browser;
  const store = new DocumentStore({
    documentId: "d1",
    userId: user,
    kind: "scratch",
    connect: server.connect(user, () => (granted.access === "write" ? "write" : "read")),
    tokens: (wanted) => {
      if (granted.refused.includes(wanted)) return Promise.reject(new TokenRefused());
      return server.tokens()(wanted);
    },
    storage,
    validate: coreValidate,
    names: (id) => Promise.resolve(id === "u-ada" ? "Ada" : undefined),
    random: () => 1,
    ...options,
  });
  Object.assign(granted, { store, storage });
  return granted;
}

/** Sets the seed of the document's settings, a scalar the schema bounds. */
export function setSeed(store: DocumentStore, value: number): void {
  store.transact((content) => {
    (content.get("settings") as Y.Map<unknown>).set("seed", value);
  });
}

export function seedOf(store: DocumentStore): unknown {
  return store.read(["settings", "seed"]);
}
