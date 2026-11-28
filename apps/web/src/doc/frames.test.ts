// SPDX-License-Identifier: AGPL-3.0-or-later
import * as encoding from "lib0/encoding";
import { describe, expect, it } from "vitest";
import { Awareness } from "y-protocols/awareness";
import * as Y from "yjs";

import * as frames from "./frames.js";

describe("binary frames", () => {
  it("round-trips the three sync messages and awareness [FR-COLLAB-004]", () => {
    const doc = new Y.Doc();
    doc.getMap("content").set("a", 1);
    const vector = Y.encodeStateVector(new Y.Doc());
    expect(frames.read(frames.step1(doc))).toMatchObject({ kind: "step1" });
    const second = frames.read(frames.step2(doc, vector));
    expect(second.kind).toBe("step2");
    const update = Y.encodeStateAsUpdate(doc);
    expect(frames.read(frames.update(update))).toEqual({ kind: "update", update });
    const awareness = new Awareness(doc);
    awareness.setLocalState({ view: { tab: "t_1" } });
    const sent = frames.read(frames.awareness(awareness, [doc.clientID]));
    expect(sent.kind).toBe("awareness");
    const other = new Awareness(new Y.Doc());
    if (sent.kind === "awareness") frames.applyAwareness(other, sent.update, "test");
    expect(other.getStates().get(doc.clientID)).toEqual({ view: { tab: "t_1" } });
    awareness.destroy();
    other.destroy();
  });

  it("ignores other channels, unknown kinds and damaged frames [FR-COLLAB-004]", () => {
    const frame = (...numbers: number[]): Uint8Array => {
      const encoder = encoding.createEncoder();
      for (const number of numbers) encoding.writeVarUint(encoder, number);
      return encoding.toUint8Array(encoder);
    };
    expect(frames.read(frame(7, 0, 0))).toEqual({ kind: "ignored" });
    expect(frames.read(frame(0, 9))).toEqual({ kind: "ignored" });
    expect(frames.read(frame(0, 0, 9, 0))).toEqual({ kind: "ignored" });
    expect(frames.read(new Uint8Array())).toEqual({ kind: "ignored" });
  });
});
