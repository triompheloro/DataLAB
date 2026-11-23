// SPDX-License-Identifier: AGPL-3.0-or-later
// Spike S2 (WP-S2), in the browser: loads the documents that the Rust program exported (the Yjs
// update format is the same) and measures load time, heap, one edit and 100,000 edits with Yjs.
// Disposable code.
import * as Y from "yjs";

const { fetch, performance, TextDecoder } = globalThis;

const EDITS = 100_000;
const BLOCK_ROWS = 1024;

async function bytes(name) {
  const answer = await fetch(`/rust/target/data/${name}`);
  return answer.ok ? new Uint8Array(await answer.arrayBuffer()) : null;
}

function heap() {
  // Chromium with --enable-precise-memory-info; the page is fresh for each structure.
  return performance.memory.usedJSHeapSize;
}

function collect() {
  if (typeof globalThis.gc === "function") {
    globalThis.gc();
  }
}

/** A seeded generator, so that the edits are the same on every run. */
function seeded(seed) {
  let state = seed >>> 0;
  return (n) => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state % n;
  };
}

function edits(apply) {
  const below = seeded(7);
  const start = performance.now();
  for (let index = 0; index < EDITS; index += 1) {
    const row = below(100_000);
    const column = below(50);
    apply(row, column, below(3) === 0 ? `text${String(below(1000))}` : below(1_000_000) / 100);
  }
  return performance.now() - start;
}

function oneEdit(doc, key, value) {
  let sent = null;
  const listen = (update) => {
    sent = update;
  };
  doc.on("update", listen);
  const start = performance.now();
  doc.getMap("cells").set(key, value);
  const editMs = performance.now() - start;
  doc.off("update", listen);
  return { editMs, update: sent };
}

function load(update) {
  const doc = new Y.Doc();
  Y.applyUpdate(doc, update);
  return doc;
}

async function measureMap() {
  const update = await bytes("map.bin");
  collect();
  const before = heap();
  const start = performance.now();
  const doc = load(update);
  const loadMs = performance.now() - start;
  collect();
  const memory = heap() - before;
  const { editMs, update: sent } = oneEdit(doc, "4242:7", 12.5);
  const editsMs = edits((row, column, value) => {
    doc.getMap("cells").set(`${String(row)}:${String(column)}`, value);
  });
  const after = Y.encodeStateAsUpdate(doc).length;
  return {
    structure: "map",
    encoded_bytes: update.length,
    load_ms: Math.round(loadMs),
    heap_bytes: memory,
    edit_ms: editMs,
    update_bytes: sent.length,
    edits: EDITS,
    edits_ms: Math.round(editsMs),
    after_edits_bytes: after,
  };
}

async function blockUpdates() {
  const found = [];
  for (let block = 0; ; block += 1) {
    const update = await bytes(`block-${String(block)}.bin`);
    if (update === null) {
      return found;
    }
    found.push(update);
  }
}

async function measureBlocks(partial) {
  const updates = partial ? [await bytes("block-0.bin")] : await blockUpdates();
  collect();
  const before = heap();
  const start = performance.now();
  const docs = updates.map(load);
  const loadMs = performance.now() - start;
  collect();
  const memory = heap() - before;
  const replica = load(updates[0]);
  const { editMs, update: sent } = oneEdit(docs[0], "42:7", 12.5);
  const applied = performance.now();
  Y.applyUpdate(replica, sent);
  const replicaMs = performance.now() - applied;
  const result = {
    structure: partial ? "blocks-partial" : "blocks",
    documents: docs.length,
    encoded_bytes: updates.reduce((total, update) => total + update.length, 0),
    load_ms: Math.round(loadMs),
    heap_bytes: memory,
    edit_ms: editMs,
    update_bytes: sent.length,
    replica_apply_ms: replicaMs,
  };
  if (!partial) {
    result.edits = EDITS;
    result.edits_ms = Math.round(
      edits((row, column, value) => {
        docs[Math.floor(row / BLOCK_ROWS)]
          .getMap("cells")
          .set(`${String(row)}:${String(column)}`, value);
      }),
    );
    result.after_edits_bytes = docs.reduce(
      (total, doc) => total + Y.encodeStateAsUpdate(doc).length,
      0,
    );
  }
  return result;
}

/** The plain snapshot of the `ops` structure: row u32, column u16, tag u8, value. */
function readSnapshot(update) {
  const view = new DataView(update.buffer, update.byteOffset, update.byteLength);
  const decoder = new TextDecoder();
  const cells = new Map();
  let at = 0;
  while (at < update.length) {
    const row = view.getUint32(at, true);
    const column = view.getUint16(at + 4, true);
    const tag = view.getUint8(at + 6);
    at += 7;
    let value;
    if (tag === 0) {
      value = view.getFloat64(at, true);
      at += 8;
    } else {
      const length = view.getUint32(at, true);
      value = decoder.decode(update.subarray(at + 4, at + 4 + length));
      at += 4 + length;
    }
    cells.set(row * 65536 + column, value);
  }
  return cells;
}

async function measureOps() {
  const update = await bytes("snapshot.bin");
  collect();
  const before = heap();
  const start = performance.now();
  const cells = readSnapshot(update);
  const log = new Y.Doc();
  const loadMs = performance.now() - start;
  collect();
  const memory = heap() - before;
  let sent = null;
  log.on("update", (found) => {
    sent = found;
  });
  const edit = performance.now();
  log.getArray("ops").push(["4242:7:n12.5"]);
  const editMs = performance.now() - edit;
  const editsMs = edits((row, column, value) => {
    log.getArray("ops").push([`${String(row)}:${String(column)}:${String(value)}`]);
  });
  return {
    structure: "ops",
    cells: cells.size,
    encoded_bytes: update.length,
    load_ms: Math.round(loadMs),
    heap_bytes: memory,
    edit_ms: editMs,
    update_bytes: sent.length,
    edits: EDITS,
    edits_ms: Math.round(editsMs),
    after_edits_bytes: update.length + Y.encodeStateAsUpdate(log).length,
  };
}

globalThis.measure = async (structure) => {
  if (structure === "map") {
    return measureMap();
  }
  if (structure === "blocks" || structure === "blocks-partial") {
    return measureBlocks(structure === "blocks-partial");
  }
  return measureOps();
};
