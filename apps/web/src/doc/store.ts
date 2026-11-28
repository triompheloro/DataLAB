// SPDX-License-Identifier: AGPL-3.0-or-later
// The document store: one shared document per open editor (FR-COLLAB-004, -005, -006). It
// speaks realtime.md's "Document sync" to the sync service, keeps the unsent changes in the
// browser, shows who is present, and undoes only the local user's changes. Editors use its typed
// access (`read`, `transact`, `observe`) and never the Yjs document directly. The store follows
// the decisions of #158 (10 to 13) and of #166.
import { Awareness, removeAwarenessStates } from "y-protocols/awareness";
import * as Y from "yjs";

import * as frames from "./frames.js";
import { recordKey, type StoragePort, type StoredState } from "./storage.js";
import type { Connect, Message, Transport } from "./transport.js";

/** Why a document call is refused by the document core: the rule's code and the node's path. */
export interface Problem {
  readonly code: string;
  readonly node: string;
  readonly limit: number | null;
}

/** A local change the document core refused, before it was applied or sent. */
export class InvalidChange extends Error {
  readonly problem: Problem;
  constructor(problem: Problem) {
    super(problem.node === "" ? problem.code : `${problem.code} at ${problem.node}`);
    this.name = "InvalidChange";
    this.problem = problem;
  }
}

/** A change attempted while the document is read-only. */
export class ReadOnly extends Error {
  constructor() {
    super("the document is read-only");
    this.name = "ReadOnly";
  }
}

/** The API refused a document token: the user may no longer open the document this way. */
export class TokenRefused extends Error {
  constructor() {
    super("the document token was refused");
    this.name = "TokenRefused";
  }
}

export type Access = "read" | "write";

export interface Token {
  readonly token: string;
  /** Milliseconds since the epoch. */
  readonly expiresAt: number;
}

export type ConnectionState = "connecting" | "connected" | "reconnecting" | "offline" | "closed";

/** What the interface shows: the connection, the save state, and the access. */
export interface Status {
  readonly connection: ConnectionState;
  readonly access: Access;
  /** True when edits are refused: a read access, or the permission was lost. */
  readonly readOnly: boolean;
  readonly permissionLost: boolean;
  /** Every local change is acknowledged by the server. */
  readonly saved: boolean;
  /** The document is gone (404) or its schema is newer than this build (`migrate`). */
  readonly reason: "not_found" | "reload_required" | "too_large" | null;
  /** Local changes were thrown away: the server refused them (`rejected`), the document
   * conflicted with its schema (`conflict`), or a binding wrote something invalid (`invalid`).
   * Stays until `dismissDiscarded()`. */
  readonly discarded: "rejected" | "conflict" | "invalid" | null;
  /** The browser's own copy could not be written. */
  readonly storageFailed: boolean;
  /** Changes with each replacement of the Yjs document (after a refused update). */
  readonly epoch: number;
}

/** Someone else present in the document. */
export interface Person {
  readonly userId: string;
  /** Resolved from the directory; undefined until known. */
  readonly name: string | undefined;
  /** `presence-1` … `presence-8`, set by the server. */
  readonly color: string;
  readonly selection: unknown;
  readonly editing: unknown;
  readonly view: unknown;
}

/** What the local user publishes about themselves; the `user` part is the server's. */
export interface LocalPresence {
  readonly selection?: { readonly kind: string; readonly [key: string]: unknown };
  readonly editing?: Record<string, unknown>;
  readonly view?: Record<string, unknown>;
}

export interface StoreOptions {
  readonly documentId: string;
  /** The signed-in user: the browser's copy of the document is theirs alone. */
  readonly userId: string;
  readonly kind: string;
  /** The access the user wants; `write` falls back to `read` when the permission is lost. */
  readonly access?: Access;
  readonly connect: Connect;
  readonly tokens: (access: Access) => Promise<Token>;
  readonly storage: StoragePort;
  /** Whether `update` is valid on `state`: null, or the problem (the document core). */
  readonly validate: (state: Uint8Array, update: Uint8Array) => Problem | null;
  /** A person's display name from the directory. */
  readonly names?: (userId: string) => Promise<string | undefined>;
  /** The document schema version this build knows. */
  readonly clientSchema?: number;
  /** Whether the browser says it is online. */
  readonly online?: () => boolean;
  readonly random?: () => number;
}

export const REFRESH_MARGIN_MS = 30_000;
/** A message over this closes the connection with 4413 (realtime.md, "Limits"). */
export const MAX_MESSAGE_BYTES = 1_048_576;
/** An awareness state over this closes the connection with 4413. */
export const MAX_PRESENCE_BYTES = 4096;
export const BACKOFF_FIRST_MS = 500;
export const BACKOFF_MAX_MS = 30_000;
/** Failed attempts after which the state is `offline` rather than `reconnecting`. */
export const OFFLINE_AFTER = 3;
/** Edits closer than this form one undo step (Yjs's default; collaboration.md "Undo"). */
export const UNDO_GROUP_MS = 500;
/** Without activity for this long the user's presence is withdrawn. */
export const IDLE_AFTER_MS = 5 * 60_000;

const LOCAL = Symbol("local");
const REMOTE = Symbol("remote");
const LOADED = Symbol("loaded");
const ROOT = "content";

function pathOf(shared: unknown, path: readonly (string | number)[]): unknown {
  let node = shared;
  for (const step of path) {
    if (node instanceof Y.Map) {
      node = node.get(String(step));
    } else if (node instanceof Y.Array) {
      node = node.get(Number(step));
    } else {
      return undefined;
    }
  }
  return node instanceof Y.AbstractType ? (node.toJSON() as unknown) : node;
}

function same(a: Uint8Array | undefined, b: Uint8Array): boolean {
  return a !== undefined && a.length === b.length && a.every((byte, at) => byte === b[at]);
}

function freeze(status: Status): Status {
  return Object.freeze(status);
}

export class DocumentStore {
  readonly #options: StoreOptions;
  #doc = new Y.Doc();
  #awareness = new Awareness(this.#doc);
  #undo = this.#newUndo();
  #status: Status;
  #wanted: Access;
  #transport: Transport | null = null;
  #started = false;
  #closed = false;
  #unsent: Uint8Array[] = [];
  /** Entries other tabs left in the browser copy, by session: in this document, still stored
   * under their own keys, and removed by a save once a step 2 containing them is acknowledged
   * (#166, decision 13). */
  #adopted: Record<string, Uint8Array> = {};
  #settled: Record<string, Uint8Array> = {};
  #inFlight = 0;
  #handshaken = false;
  #failures = 0;
  #retry: ReturnType<typeof setTimeout> | undefined;
  #refresh: ReturnType<typeof setTimeout> | undefined;
  #idle: ReturnType<typeof setTimeout> | undefined;
  #saving: Promise<void> = Promise.resolve();
  #savePending = false;
  #local: LocalPresence = {};
  #withdrawn = false;
  #rejected = false;
  #ready = false;
  #stale = false;
  #tooLarge = false;
  /** The state before the transaction in progress, for the check of its update. */
  #pre: Uint8Array = new Uint8Array();
  #trial: { update: Uint8Array | null } | null = null;
  #refused: { problem: Problem; pre: Uint8Array } | null = null;
  /** The difference between the server's clock and the browser's, in milliseconds. */
  #clockOffset = 0;
  readonly #session = crypto.randomUUID();
  readonly #key: string;
  readonly #names = new Map<string, string | undefined>();
  readonly #statusListeners = new Set<() => void>();
  readonly #docListeners = new Set<() => void>();
  readonly #presenceListeners = new Set<() => void>();

  constructor(options: StoreOptions) {
    this.#options = options;
    this.#key = recordKey(options.userId, options.documentId);
    this.#wanted = options.access ?? "write";
    this.#status = freeze({
      connection: "connecting",
      access: this.#wanted,
      readOnly: this.#wanted === "read",
      permissionLost: false,
      saved: true,
      reason: null,
      storageFailed: false,
      discarded: null,
      epoch: 0,
    });
    this.#attach();
    this.#restartIdle();
  }

  /** The Yjs document, for the editors' own bindings; replaced after a refused update. */
  get doc(): Y.Doc {
    return this.#doc;
  }

  get status(): Status {
    return this.#status;
  }

  // ---- Lifecycle ----

  /** Loads the browser's copy, then connects. */
  async start(): Promise<void> {
    if (this.#started) return;
    this.#started = true;
    try {
      // The record is read, never changed: the entries of other tabs stay where they are.
      const found: { record: StoredState | null } = { record: null };
      await this.#options.storage.update(this.#key, (current) => {
        found.record = current;
        return null;
      });
      if (found.record !== null && !this.#isClosed()) {
        Y.applyUpdate(this.#doc, found.record.state, LOADED);
        this.#adopted = { ...found.record.unsent };
        this.#refreshSaved();
      }
    } catch {
      this.#set({ storageFailed: true });
    }
    if (!this.#isClosed()) void this.#attempt();
  }

  /** Ends the connection and the timers; the browser's copy stays. */
  close(): void {
    this.#closed = true;
    clearTimeout(this.#retry);
    clearTimeout(this.#refresh);
    clearTimeout(this.#idle);
    this.#drop();
    this.#awareness.destroy();
    this.#undo.destroy();
    this.#set({ connection: "closed" });
  }

  /** Tries to connect now, without waiting for the back-off (the browser came back online). */
  retryNow(): void {
    if (this.#closed || this.#transport !== null || this.#status.connection === "closed") return;
    clearTimeout(this.#retry);
    void this.#attempt();
  }

  // ---- Typed access for editors ----

  /** The value at `path` of the document's content, as plain JSON. */
  read(path: readonly (string | number)[] = []): unknown {
    return pathOf(this.#doc.getMap(ROOT), path);
  }

  /**
   * Changes the content in one transaction. The document core checks the change before it is
   * kept or sent: a refused change throws `InvalidChange`, and the document is rebuilt from its
   * state before the change (the undo history is lost, and `status.epoch` changes), so that
   * nothing the server never saw is left in it.
   */
  transact(change: (content: Y.Map<unknown>) => void): void {
    if (this.#status.readOnly) throw new ReadOnly();
    this.#trial = { update: null };
    try {
      this.#doc.transact(() => {
        change(this.#doc.getMap(ROOT));
      }, LOCAL);
    } finally {
      const made = this.#trial.update;
      this.#trial = null;
      if (made !== null) this.#settle(this.#pre, made);
    }
  }

  /** Checks a local update against the document core and the size limit; null when fit. */
  #check(before: Uint8Array, update: Uint8Array): Problem | null {
    // The limit is on the frame: its header counts.
    if (frames.update(update).length > MAX_MESSAGE_BYTES) {
      return { code: "too_large", node: "", limit: MAX_MESSAGE_BYTES };
    }
    try {
      return this.#options.validate(before, update);
    } catch (error) {
      // A core that cannot judge (for example on a document it cannot read) refuses.
      const problem = (error as { problem?: Problem }).problem;
      return problem ?? { code: "unchecked", node: "", limit: null };
    }
  }

  #settle(before: Uint8Array, made: Uint8Array): void {
    const problem = this.#check(before, made);
    if (problem === null) {
      this.#kept(made);
      return;
    }
    this.#replace(before, true);
    throw new InvalidChange(problem);
  }

  /** Calls `listener` after every change of the document, local or remote. */
  observe(listener: () => void): () => void {
    this.#docListeners.add(listener);
    return () => this.#docListeners.delete(listener);
  }

  /** Calls `listener` when the status changes. */
  subscribe(listener: () => void): () => void {
    this.#statusListeners.add(listener);
    return () => this.#statusListeners.delete(listener);
  }

  // ---- Undo (FR-COLLAB-005) ----

  undo(): void {
    if (this.#status.readOnly) throw new ReadOnly();
    this.#undo.undo();
    this.#afterUndo();
  }

  redo(): void {
    if (this.#status.readOnly) throw new ReadOnly();
    this.#undo.redo();
    this.#afterUndo();
  }

  /** An undo or a redo is a local change like any other: refused, it is rolled back. */
  #afterUndo(): void {
    const refused = this.#refused;
    if (refused === null) return;
    this.#refused = null;
    this.#replace(refused.pre, true);
    throw new InvalidChange(refused.problem);
  }

  canUndo(): boolean {
    return this.#undo.canUndo();
  }

  canRedo(): boolean {
    return this.#undo.canRedo();
  }

  /** Ends the current undo step, so that the next change starts a new one. */
  endUndoStep(): void {
    this.#undo.stopCapturing();
  }

  // ---- Presence (FR-COLLAB-004) ----

  /** Publishes the user's selection, editing position and view; `undefined` keeps a part. */
  setPresence(next: LocalPresence): void {
    const merged = { ...this.#local, ...next };
    // A state over 4 KiB would close the connection: it is not published (decision 7).
    if (new TextEncoder().encode(JSON.stringify(merged)).length > MAX_PRESENCE_BYTES) return;
    this.#local = merged;
    if (!this.#withdrawn) this.#awareness.setLocalState({ ...this.#local });
    this.#restartIdle();
  }

  /** The other people present, one entry per person. */
  people(): Person[] {
    const found = new Map<string, Person>();
    for (const [client, state] of this.#awareness.getStates()) {
      const user = (state as { user?: { id?: unknown; color?: unknown } }).user;
      if (client === this.#doc.clientID || typeof user?.id !== "string") continue;
      const here = state as Record<string, unknown>;
      found.set(user.id, {
        userId: user.id,
        name: this.#names.get(user.id),
        color: typeof user.color === "string" ? user.color : "presence-1",
        selection: here.selection,
        editing: here.editing,
        view: here.view,
      });
      this.#resolve(user.id);
    }
    return [...found.values()];
  }

  subscribePresence(listener: () => void): () => void {
    this.#presenceListeners.add(listener);
    return () => this.#presenceListeners.delete(listener);
  }

  /** The user did something: presence is published again after a withdrawal for idleness. */
  activity(): void {
    this.#restartIdle();
    if (this.#withdrawn) {
      this.#withdrawn = false;
      this.#awareness.setLocalState({ ...this.#local });
    }
  }

  #restartIdle(): void {
    clearTimeout(this.#idle);
    this.#idle = setTimeout(() => {
      this.#withdrawn = true;
      this.#awareness.setLocalState(null);
    }, IDLE_AFTER_MS);
  }

  // ---- Unsent changes ----

  /** The local changes the server has not acknowledged, as one update; null when none. */
  unsentChanges(): Uint8Array | null {
    const all = [...this.#unsent, ...Object.values(this.#adopted)];
    return all.length === 0 ? null : Y.mergeUpdates(all);
  }

  #own(): Uint8Array | null {
    return this.#unsent.length === 0 ? null : Y.mergeUpdates(this.#unsent);
  }

  // ---- Document and awareness wiring ----

  #newUndo(): Y.UndoManager {
    return new Y.UndoManager(this.#doc.getMap(ROOT), {
      trackedOrigins: new Set([LOCAL]),
      captureTimeout: UNDO_GROUP_MS,
    });
  }

  #attach(): void {
    const doc = this.#doc;
    doc.on("beforeTransaction", (transaction: Y.Transaction) => {
      if (transaction.origin !== REMOTE && transaction.origin !== LOADED) {
        this.#pre = Y.encodeStateAsUpdate(doc);
      }
    });
    doc.on("update", (bytes: Uint8Array, origin: unknown) => {
      if (origin === REMOTE || origin === LOADED) {
        this.#save();
        for (const listener of this.#docListeners) listener();
        return;
      }
      if (this.#trial !== null && origin === LOCAL) {
        this.#trial.update = bytes;
        return;
      }
      // Any other local origin (an undo, a binding writing to `doc`) is checked too.
      const pre = this.#pre;
      const problem = this.#check(pre, bytes);
      if (problem === null) {
        this.#kept(bytes);
        return;
      }
      const refused = { problem, pre };
      this.#refused = refused;
      queueMicrotask(() => {
        if (this.#refused === refused) {
          this.#refused = null;
          this.#replace(pre, true);
          this.#set({ discarded: "invalid" });
        }
      });
    });
    this.#awareness.on(
      "update",
      (change: { added: number[]; updated: number[]; removed: number[] }, origin: unknown) => {
        if (origin !== REMOTE) {
          const own = [...change.added, ...change.updated, ...change.removed].filter(
            (client) => client === this.#doc.clientID,
          );
          if (own.length > 0) this.#send(frames.awareness(this.#awareness, own), false);
        } else {
          for (const listener of this.#presenceListeners) listener();
        }
      },
    );
  }

  /** A local change that the core accepted: it is unsent until acknowledged. */
  #kept(bytes: Uint8Array): void {
    this.#unsent.push(bytes);
    this.#refreshSaved();
    this.#send(frames.update(bytes), true);
    this.#save();
    for (const listener of this.#docListeners) listener();
  }

  /** The server refused an update: local state is discarded and loaded again from the server. */
  #reset(reason: "rejected" | "conflict"): void {
    const lost = this.unsentChanges() !== null;
    this.#unsent = [];
    this.#adopted = {};
    this.#settled = {};
    this.#replace(null, false);
    // Edits wait for the server's state: on the empty document nothing can be checked.
    this.#stale = true;
    this.#set({ discarded: lost ? reason : this.#status.discarded });
    this.#refreshReadOnly();
    // Only this tab's own entry goes; the others' stay, and the state shrinks to them.
    this.#chain(async () => {
      await this.#options.storage.update(this.#key, (current) => {
        if (current === null) return null;
        const others = Object.fromEntries(
          Object.entries(current.unsent).filter(([session]) => session !== this.#session),
        );
        const kept = Object.values(others);
        return kept.length === 0 ? undefined : { state: Y.mergeUpdates(kept), unsent: others };
      });
    });
  }

  /** The user has seen that changes were discarded. */
  dismissDiscarded(): void {
    this.#set({ discarded: null });
  }

  #refreshReadOnly(): void {
    this.#set({
      readOnly:
        this.#status.access === "read" ||
        this.#status.permissionLost ||
        this.#stale ||
        this.#tooLarge,
    });
  }

  /** Replaces the Yjs document, by an empty one or by `state`. */
  #replace(state: Uint8Array | null, keepUnsent: boolean): void {
    this.#awareness.destroy();
    this.#undo.destroy();
    this.#doc.destroy();
    this.#doc = new Y.Doc();
    if (state !== null) Y.applyUpdate(this.#doc, state, LOADED);
    this.#awareness = new Awareness(this.#doc);
    this.#undo = this.#newUndo();
    if (!keepUnsent) this.#unsent = [];
    this.#attach();
    this.#set({ epoch: this.#status.epoch + 1 });
    this.#refreshSaved();
    for (const listener of this.#docListeners) listener();
    if (!this.#withdrawn) this.#awareness.setLocalState({ ...this.#local });
  }

  #save(): void {
    if (this.#savePending) return;
    this.#savePending = true;
    this.#chain(async () => {
      this.#savePending = false;
      const mine = Y.encodeStateAsUpdate(this.#doc);
      const unsent = this.#own();
      const settled = this.#settled;
      // Merged with what another tab kept, never written over it. This tab's entry is the only
      // one it replaces; an adopted entry goes once its changes were acknowledged and only if it
      // is still what was adopted.
      await this.#options.storage.update(this.#key, (current) => {
        const others = Object.fromEntries(
          Object.entries(current?.unsent ?? {}).filter(
            ([session, entry]) =>
              session !== this.#session && !(session in settled && same(settled[session], entry)),
          ),
        );
        return {
          state: current === null ? mine : Y.mergeUpdates([current.state, mine]),
          unsent: unsent === null ? others : { ...others, [this.#session]: unsent },
        };
      });
      this.#settled = {};
      if (this.#status.storageFailed) this.#set({ storageFailed: false });
    });
  }

  #chain(work: () => Promise<void>): void {
    this.#saving = this.#saving.then(async () => {
      try {
        await work();
      } catch {
        this.#set({ storageFailed: true });
      }
    });
  }

  /** Resolves when the browser's copy is up to date with the document. */
  flushed(): Promise<void> {
    return this.#saving;
  }

  #resolve(userId: string): void {
    const names = this.#options.names;
    if (names === undefined || this.#names.has(userId)) return;
    this.#names.set(userId, undefined);
    void names(userId)
      .then((name) => {
        if (name === undefined) return;
        this.#names.set(userId, name);
        for (const listener of this.#presenceListeners) listener();
      })
      .catch(() => undefined);
  }

  // ---- Status ----

  #set(change: Partial<Status>): void {
    const next = freeze({ ...this.#status, ...change });
    if (JSON.stringify(next) === JSON.stringify(this.#status)) return;
    this.#status = next;
    for (const listener of this.#statusListeners) listener();
  }

  #refreshSaved(): void {
    this.#set({
      saved:
        this.#unsent.length === 0 &&
        Object.keys(this.#adopted).length === 0 &&
        this.#inFlight === 0,
    });
  }

  // ---- Connection ----

  #send(message: Message, update: boolean): void {
    if (this.#transport === null || !this.#ready) return;
    if (update && (!this.#handshaken || this.#status.access !== "write" || this.#tooLarge)) return;
    if (update) this.#inFlight += 1;
    this.#transport.send(message);
  }

  #drop(): void {
    const transport = this.#transport;
    this.#transport = null;
    if (transport !== null) {
      transport.onOpen = transport.onMessage = transport.onClose = null;
      transport.close();
    }
    clearTimeout(this.#refresh);
    this.#inFlight = 0;
    this.#refreshSaved();
    this.#handshaken = false;
    this.#ready = false;
    this.#rejected = false;
    const others = [...this.#awareness.getStates().keys()].filter((c) => c !== this.#doc.clientID);
    removeAwarenessStates(this.#awareness, others, REMOTE);
  }

  /** Whether `close` was called; read through a method since it changes while awaiting. */
  #isClosed(): boolean {
    return this.#closed;
  }

  async #attempt(): Promise<void> {
    if (this.#closed) return;
    let token: Token;
    try {
      token = await this.#options.tokens(this.#wanted);
    } catch (error) {
      if (this.#isClosed()) return;
      if (error instanceof TokenRefused && this.#wanted === "write") {
        this.#lostPermission();
      } else if (error instanceof TokenRefused) {
        // Not even a read token: nothing more can be done with this document.
        this.#set({ connection: "closed", permissionLost: true });
        this.#refreshReadOnly();
      } else {
        this.#failed();
      }
      return;
    }
    if (this.#isClosed()) return;
    const transport = this.#options.connect();
    this.#transport = transport;
    transport.onOpen = () => {
      const auth = { type: "auth", token: token.token, client_schema: this.#options.clientSchema };
      transport.send(JSON.stringify(auth));
    };
    transport.onMessage = (message) => {
      this.#received(message, token);
    };
    transport.onClose = (code) => {
      this.#ended(transport, code);
    };
  }

  #received(message: Message, token: Token): void {
    if (typeof message !== "string") {
      this.#frame(frames.read(message));
      return;
    }
    let control: { type?: string; [key: string]: unknown };
    try {
      control = JSON.parse(message) as typeof control;
    } catch {
      return;
    }
    switch (control.type) {
      case "ready": {
        const access = control.access === "read" ? "read" : "write";
        const serverTime = control.server_time;
        this.#clockOffset =
          typeof serverTime === "number" && serverTime > 0 ? serverTime * 1000 - Date.now() : 0;
        this.#failures = 0;
        this.#ready = true;
        this.#set({ connection: "connected", access });
        this.#refreshReadOnly();
        this.#scheduleRefresh(token, this.#transport);
        this.#transport?.send(frames.step1(this.#doc));
        if (!this.#withdrawn) this.#awareness.setLocalState({ ...this.#local });
        this.#transport?.send(frames.awareness(this.#awareness, [this.#doc.clientID]));
        break;
      }
      case "ack":
        this.#inFlight = Math.max(0, this.#inFlight - 1);
        if (this.#inFlight === 0 && this.#handshaken && this.#status.access === "write") {
          this.#unsent = [];
          // The step 2 contained what other tabs left: their entries can go.
          this.#settled = { ...this.#settled, ...this.#adopted };
          this.#adopted = {};
          this.#save();
        }
        this.#refreshSaved();
        break;
      case "reject":
        this.#rejected = true;
        this.#reset("rejected");
        break;
      case "revoked":
        this.#lostPermission();
        break;
      case "migrate":
        this.#set({ reason: "reload_required" });
        break;
      default:
    }
  }

  #frame(frame: frames.Frame): void {
    switch (frame.kind) {
      case "step1":
        this.#handshaken = true;
        if (this.#status.access === "write" && !this.#status.permissionLost) {
          const answer = frames.step2(this.#doc, frame.vector);
          // Too large to send (it would close the connection with 4413): the changes stay,
          // readable, and the document is read-only (#166, decision 8).
          this.#tooLarge = answer.length > MAX_MESSAGE_BYTES;
          this.#set({ reason: this.#tooLarge ? "too_large" : null });
          this.#refreshReadOnly();
          if (!this.#tooLarge) {
            this.#inFlight += 1;
            this.#transport?.send(answer);
          }
        }
        break;
      case "step2":
      case "update":
        try {
          Y.applyUpdate(this.#doc, frame.update, REMOTE);
          if (frame.kind === "step2" && this.#stale) {
            this.#stale = false;
            this.#refreshReadOnly();
          }
        } catch {
          this.#transport?.close();
        }
        break;
      case "awareness":
        frames.applyAwareness(this.#awareness, frame.update, REMOTE);
        break;
      default:
    }
  }

  #scheduleRefresh(token: Token, transport: Transport | null): void {
    clearTimeout(this.#refresh);
    // The token's expiry is the server's clock: the browser's may be off (decision on #167).
    const wait = Math.max(
      token.expiresAt - (Date.now() + this.#clockOffset) - REFRESH_MARGIN_MS,
      0,
    );
    this.#refresh = setTimeout(() => {
      void this.#renew(transport);
    }, wait);
  }

  /** Renews the token of the connection `started` it, and of no other that came since. */
  async #renew(started: Transport | null): Promise<void> {
    try {
      const fresh = await this.#options.tokens(this.#wanted);
      if (this.#transport === null || this.#transport !== started) return;
      this.#transport.send(JSON.stringify({ type: "refresh", token: fresh.token }));
      this.#scheduleRefresh(fresh, started);
    } catch (error) {
      if (error instanceof TokenRefused && this.#transport === started) {
        this.#lostPermission();
      }
      // Another failure: the connection ends at the token's expiry (4401) and is reopened.
    }
  }

  #ended(transport: Transport, code: number): void {
    if (this.#transport !== transport || this.#closed) return;
    const refused = this.#rejected;
    const wasReady = this.#ready;
    this.#drop();
    switch (code) {
      case 4401:
        if (wasReady) {
          // The token expired in use: a fresh one is asked for at once.
          this.#set({ connection: "reconnecting" });
          void this.#attempt();
        } else {
          // Refused before ready: the service may not know the key yet (#158, decision 21).
          this.#failed();
        }
        return;
      case 4403:
        this.#lostPermission();
        return;
      case 4404:
        this.#set({ connection: "closed", reason: "not_found" });
        return;
      case 4409:
        if (!refused) this.#reset("conflict");
        this.#failed();
        return;
      default:
        this.#failed();
    }
  }

  /** The permission was lost: edits are refused, unsent changes are kept, and the document is
   * read again through a read token when the user still may read it. */
  #lostPermission(): void {
    this.#drop();
    clearTimeout(this.#retry);
    this.#wanted = "read";
    this.#set({ permissionLost: true, access: "read", connection: "reconnecting" });
    this.#refreshReadOnly();
    void this.#attempt();
  }

  #failed(): void {
    this.#failures += 1;
    const online = this.#options.online?.() ?? true;
    this.#set({
      connection: !online || this.#failures >= OFFLINE_AFTER ? "offline" : "reconnecting",
    });
    const base = Math.min(BACKOFF_MAX_MS, BACKOFF_FIRST_MS * 2 ** (this.#failures - 1));
    const wait = base * (0.5 + (this.#options.random ?? Math.random)() / 2);
    clearTimeout(this.#retry);
    this.#retry = setTimeout(() => void this.#attempt(), wait);
  }
}
