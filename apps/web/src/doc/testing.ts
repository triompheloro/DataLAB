// SPDX-License-Identifier: AGPL-3.0-or-later
// A sync service in memory, for the tests of the store and of the editors above it: it speaks
// realtime.md's "Document sync" (auth, ready, steps, acknowledgements, awareness with the `user`
// set from the token, refusals and close codes) over fake transports, with controls to cut the
// network and to close connections. It is not a model of persistence or of schema validation.
import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import * as Y from "yjs";

import * as frames from "./frames.js";
import type { Access, Token } from "./store.js";
import type { Connect, Message, Transport } from "./transport.js";

interface Peer {
  readonly id: number;
  readonly user: string;
  readonly access: Access;
  readonly transport: FakeTransport;
  ready: boolean;
  clients: Set<number>;
}

/** What dl-sync enforces (realtime.md, "Limits" and "Presence"). */
const MESSAGE_LIMIT = 1_048_576;
const STATE_LIMIT = 4096;
const CLIENT_IDS = 8;
const STATE_KEYS = new Set(["user", "selection", "editing", "view"]);

class FakeTransport implements Transport {
  onOpen: (() => void) | null = null;
  onMessage: ((message: Message) => void) | null = null;
  onClose: ((code: number) => void) | null = null;
  readonly sent: Message[] = [];
  closed = false;
  constructor(
    readonly toServer: (message: Message) => void,
    readonly onClosed: () => void,
  ) {}
  send(message: Message): void {
    this.sent.push(message);
    this.toServer(message);
  }
  close(): void {
    if (!this.closed) {
      this.closed = true;
      this.onClosed();
    }
  }
  /** The server ends the connection. */
  end(code: number): void {
    if (this.closed) return;
    this.closed = true;
    this.onClose?.(code);
  }
}

export class FakeServer {
  readonly doc = new Y.Doc();
  readonly peers = new Set<Peer>();
  readonly states = new Map<number, { clock: number; state: unknown; peer: Peer }>();
  readonly texts: Record<string, unknown>[] = [];
  down = false;
  seq = 0;
  /** The close codes the server sent, in order. */
  readonly closes: number[] = [];
  /** How far the server's clock is ahead of the test's, in seconds. */
  clockOffsetSeconds = 0;
  /** When set, the next update is refused with this rule and the connection closes with 4409. */
  refuseNext: { reason: string; path: string } | null = null;
  /** The next authentications refused with 4401 before `ready`, as when keys are not loaded. */
  refuseAuth = 0;
  /** While true, an `auth` is kept and answered by `release()`: the connection is open but not
   * ready. */
  holdAuth = false;
  readonly #held: (() => void)[] = [];
  /** Whether updates are acknowledged. */
  acknowledging = true;

  constructor(initial: Uint8Array) {
    Y.applyUpdate(this.doc, initial);
  }

  /** The connect function of one browser: its user and the access its token will grant. */
  connect(user: string, access: () => Access = () => "write"): Connect {
    return () => {
      const peer: Peer = {
        id: this.peers.size + 1,
        user,
        access: access(),
        transport: new FakeTransport(
          (message) => {
            this.#handle(peer, message);
          },
          () => {
            this.#left(peer);
          },
        ),
        ready: false,
        clients: new Set(),
      };
      this.#unauthenticated.add(peer);
      this.peers.add(peer);
      queueMicrotask(() => {
        if (this.down) {
          peer.transport.end(1006);
          this.peers.delete(peer);
        } else {
          peer.transport.onOpen?.();
        }
      });
      return peer.transport;
    };
  }

  /** A token source for `connect`: always valid for 5 minutes. */
  tokens(now: () => number = Date.now): (access: Access) => Promise<Token> {
    return (access) => Promise.resolve({ token: `token-${access}`, expiresAt: now() + 300_000 });
  }

  /** The network is cut: every connection ends and none can be made. */
  cut(): void {
    this.down = true;
    this.close(1006);
  }

  /** Answers the `auth` messages kept while `holdAuth` was true. */
  release(): void {
    this.holdAuth = false;
    for (const answer of this.#held.splice(0)) answer();
  }

  restore(): void {
    this.down = false;
  }

  close(code: number): void {
    for (const peer of [...this.peers]) {
      peer.transport.end(code);
      this.#left(peer);
    }
  }

  send(peer: Peer, message: Message): void {
    if (!peer.transport.closed) peer.transport.onMessage?.(message);
  }

  readonly #unauthenticated = new Set<Peer>();

  /** The server ends a connection, as the service does. */
  #end(peer: Peer, code: number): void {
    this.closes.push(code);
    peer.transport.end(code);
    this.#left(peer);
  }

  #control(peer: Peer, body: Record<string, unknown>): void {
    this.send(peer, JSON.stringify(body));
  }

  #handle(peer: Peer, message: Message): void {
    if (peer.transport.closed) return;
    if (message.length > MESSAGE_LIMIT) {
      this.#end(peer, 4413);
      return;
    }
    if (
      this.#unauthenticated.has(peer) &&
      !(typeof message === "string" && message.includes('"auth"'))
    ) {
      // Anything but `auth` first closes with 4400 (connection.rs).
      this.#end(peer, 4400);
      return;
    }
    if (typeof message === "string") {
      const control = JSON.parse(message) as { type: string };
      this.texts.push(control);
      if (control.type === "auth" && this.holdAuth) {
        this.#held.push(() => {
          this.#handle(peer, message);
        });
        return;
      }
      if (control.type === "auth" && this.refuseAuth > 0) {
        this.refuseAuth -= 1;
        this.#end(peer, 4401);
        return;
      }
      if (control.type === "auth") {
        this.#unauthenticated.delete(peer);
        peer.ready = true;
        this.#control(peer, {
          type: "ready",
          schema_version: 2,
          access: peer.access,
          server_time: Math.floor(Date.now() / 1000) + this.clockOffsetSeconds,
        });
        this.send(peer, frames.step1(this.doc));
        const present = [...this.states].filter(([, found]) => found.peer !== peer);
        if (present.length > 0) this.send(peer, this.#awareness(present.map(([client]) => client)));
      }
      return;
    }
    const frame = frames.read(message);
    if (frame.kind === "step1") {
      this.send(peer, frames.step2(this.doc, frame.vector));
    } else if (frame.kind === "step2" || frame.kind === "update") {
      this.#changed(peer, frame.update);
    } else if (frame.kind === "awareness") {
      this.#presence(peer, frame.update);
    }
  }

  #changed(peer: Peer, update: Uint8Array): void {
    if (peer.access === "read") {
      const before = Y.encodeStateAsUpdate(this.doc);
      const copy = new Y.Doc();
      Y.applyUpdate(copy, before);
      Y.applyUpdate(copy, update);
      if (Y.encodeStateAsUpdate(copy).length !== before.length) this.#end(peer, 4403);
      return;
    }
    if (this.refuseNext !== null) {
      this.#control(peer, { type: "reject", ...this.refuseNext });
      this.refuseNext = null;
      this.#end(peer, 4409);
      return;
    }
    const vector = Y.encodeStateVector(this.doc);
    Y.applyUpdate(this.doc, update, peer);
    const changed = Y.encodeStateAsUpdate(this.doc, vector).length > 2;
    if (changed) {
      this.seq += 1;
      for (const other of this.peers) {
        if (other !== peer && other.ready) this.send(other, frames.update(update));
      }
    }
    if (this.acknowledging) this.#control(peer, { type: "ack", seq: this.seq });
  }

  #presence(peer: Peer, bytes: Uint8Array): void {
    const decoder = decoding.createDecoder(bytes);
    const count = decoding.readVarUint(decoder);
    const touched: number[] = [];
    for (let at = 0; at < count; at += 1) {
      const client = decoding.readVarUint(decoder);
      const clock = decoding.readVarUint(decoder);
      const raw = decoding.readVarString(decoder);
      if (new TextEncoder().encode(raw).length > STATE_LIMIT) {
        this.#end(peer, 4413);
        return;
      }
      const parsed = JSON.parse(raw) as Record<string, unknown> | null;
      if (parsed !== null && Object.keys(parsed).some((key) => !STATE_KEYS.has(key))) {
        this.#end(peer, 4400);
        return;
      }
      if (!peer.clients.has(client) && peer.clients.size >= CLIENT_IDS) {
        this.#end(peer, 4400);
        return;
      }
      const held = this.states.get(client);
      if (held !== undefined && held.clock >= clock && parsed !== null) continue;
      peer.clients.add(client);
      const state =
        parsed === null
          ? null
          : { ...parsed, user: { id: peer.user, color: `presence-${String((peer.id % 8) + 1)}` } };
      this.states.set(client, { clock, state, peer });
      touched.push(client);
    }
    for (const other of this.peers) {
      if (other !== peer && other.ready && touched.length > 0) {
        this.send(other, this.#awareness(touched));
      }
    }
  }

  #awareness(clients: number[]): Uint8Array {
    const body = encoding.createEncoder();
    encoding.writeVarUint(body, clients.length);
    for (const client of clients) {
      const held = this.states.get(client);
      encoding.writeVarUint(body, client);
      encoding.writeVarUint(body, held?.clock ?? 0);
      encoding.writeVarString(body, JSON.stringify(held?.state ?? null));
    }
    const frame = encoding.createEncoder();
    encoding.writeVarUint(frame, 0);
    encoding.writeVarUint(frame, 1);
    encoding.writeVarUint8Array(frame, encoding.toUint8Array(body));
    return encoding.toUint8Array(frame);
  }

  #left(peer: Peer): void {
    this.peers.delete(peer);
    const gone: number[] = [];
    for (const client of peer.clients) {
      const held = this.states.get(client);
      if (held !== undefined) {
        this.states.set(client, { ...held, clock: held.clock + 1, state: null });
        gone.push(client);
      }
    }
    if (gone.length > 0) {
      for (const other of this.peers) this.send(other, this.#awareness(gone));
    }
  }
}
