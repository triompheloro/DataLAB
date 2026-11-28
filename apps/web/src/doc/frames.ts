// SPDX-License-Identifier: AGPL-3.0-or-later
// The binary frames of the document sync channel (realtime.md, "Binary frames"): a channel, a
// kind, then a Yjs sync message or a length-prefixed awareness update. Only channel 0, the
// document root, exists in M1 (#158, decision 9).
import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import * as syncProtocol from "y-protocols/sync";
import type { Awareness } from "y-protocols/awareness";
import { applyAwarenessUpdate, encodeAwarenessUpdate } from "y-protocols/awareness";
import type { Doc } from "yjs";

const ROOT_CHANNEL = 0;
const KIND_SYNC = 0;
const KIND_AWARENESS = 1;

/** A received frame, read as far as the store needs. */
export type Frame =
  | { readonly kind: "step1"; readonly vector: Uint8Array }
  | { readonly kind: "step2"; readonly update: Uint8Array }
  | { readonly kind: "update"; readonly update: Uint8Array }
  | { readonly kind: "awareness"; readonly update: Uint8Array }
  | { readonly kind: "ignored" };

function frame(kind: number, write: (encoder: encoding.Encoder) => void): Uint8Array {
  const encoder = encoding.createEncoder();
  encoding.writeVarUint(encoder, ROOT_CHANNEL);
  encoding.writeVarUint(encoder, kind);
  write(encoder);
  return encoding.toUint8Array(encoder);
}

/** Sync step 1: the state vector of `doc`. */
export function step1(doc: Doc): Uint8Array {
  return frame(KIND_SYNC, (encoder) => {
    syncProtocol.writeSyncStep1(encoder, doc);
  });
}

/** Sync step 2: what a peer with state vector `vector` lacks. */
export function step2(doc: Doc, vector: Uint8Array): Uint8Array {
  return frame(KIND_SYNC, (encoder) => {
    syncProtocol.writeSyncStep2(encoder, doc, vector);
  });
}

/** An update message. */
export function update(bytes: Uint8Array): Uint8Array {
  return frame(KIND_SYNC, (encoder) => {
    syncProtocol.writeUpdate(encoder, bytes);
  });
}

/** An awareness message for `clients`. */
export function awareness(source: Awareness, clients: number[]): Uint8Array {
  return frame(KIND_AWARENESS, (encoder) => {
    encoding.writeVarUint8Array(encoder, encodeAwarenessUpdate(source, clients));
  });
}

/** Reads a frame; anything outside the protocol, or damaged, is `ignored`. */
export function read(bytes: Uint8Array): Frame {
  try {
    const decoder = decoding.createDecoder(bytes);
    if (decoding.readVarUint(decoder) !== ROOT_CHANNEL) {
      return { kind: "ignored" };
    }
    const kind = decoding.readVarUint(decoder);
    if (kind === KIND_AWARENESS) {
      return { kind: "awareness", update: decoding.readVarUint8Array(decoder) };
    }
    if (kind !== KIND_SYNC) {
      return { kind: "ignored" };
    }
    const type = decoding.readVarUint(decoder);
    const payload = decoding.readVarUint8Array(decoder);
    if (type === syncProtocol.messageYjsSyncStep1) return { kind: "step1", vector: payload };
    if (type === syncProtocol.messageYjsSyncStep2) return { kind: "step2", update: payload };
    if (type === syncProtocol.messageYjsUpdate) return { kind: "update", update: payload };
    return { kind: "ignored" };
  } catch {
    return { kind: "ignored" };
  }
}

/** Applies a received awareness update to `target`, as coming from `origin`. */
export function applyAwareness(target: Awareness, bytes: Uint8Array, origin: unknown): void {
  applyAwarenessUpdate(target, bytes, origin);
}
