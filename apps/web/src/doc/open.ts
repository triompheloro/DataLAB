// SPDX-License-Identifier: AGPL-3.0-or-later
// Opens a document in the browser: the store wired to the page's own origin (the sync channel
// through the gateway, the token and directory through the API client), the browser's IndexedDB
// and the document core in WebAssembly (repository.md, `src/doc`).
import { initialise, validate } from "@datalab/core-wasm";

import { api, call } from "../data/api.js";
import { ApiError } from "../data/problem.js";
import { fetchProfile } from "../data/profile.js";
import { track } from "./registry.js";
import { indexedDbStorage } from "./storage.js";
import { type Access, DocumentStore, type Problem, type Token, TokenRefused } from "./store.js";
import { webSocketConnect } from "./transport.js";

let core: Promise<void> | undefined;

/** Loads the document core once. */
function loadCore(): Promise<void> {
  core ??= initialise(new URL("../../../../target/core-wasm/pkg/core_bg.wasm", import.meta.url));
  return core;
}

export async function documentToken(documentId: string, access: Access): Promise<Token> {
  try {
    const answer = await call(() =>
      api.POST("/api/v1/documents/{document_id}/token", {
        params: { path: { document_id: documentId } },
        body: { access },
      }),
    );
    return { token: answer.token, expiresAt: Date.parse(answer.expires_at) };
  } catch (error) {
    if (
      error instanceof ApiError &&
      (error.problem.status === 403 || error.problem.status === 404)
    ) {
      throw new TokenRefused();
    }
    throw error;
  }
}

export async function displayName(userId: string): Promise<string | undefined> {
  const person = await call(() =>
    api.GET("/api/v1/users/{user_id}", { params: { path: { user_id: userId } } }),
  );
  return person.display_name;
}

/** The store of one document of `kind`, started; close it when the editor goes away. */
export async function openDocument(
  documentId: string,
  kind: string,
  access: Access = "write",
): Promise<DocumentStore> {
  // Nothing of the browser's copies is read before the user is known (#166, decision 11).
  const [, profile] = await Promise.all([loadCore(), fetchProfile()]);
  const store = track(
    new DocumentStore({
      documentId,
      userId: profile.id,
      kind,
      access,
      connect: webSocketConnect(documentId),
      tokens: (wanted) => documentToken(documentId, wanted),
      storage: indexedDbStorage(),
      validate: (state, update): Problem | null =>
        validate(kind, { root: state, blocks: [] }, update),
      names: displayName,
      online: () => navigator.onLine,
    }),
  );
  window.addEventListener("online", () => {
    store.retryNow();
  });
  await store.start();
  return store;
}
