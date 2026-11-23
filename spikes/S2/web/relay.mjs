// SPDX-License-Identifier: AGPL-3.0-or-later
// Spike S2 (WP-S2): editors typing in the same tab through a minimal relay. The relay forwards
// each frame to every other editor, as the sync service does; each editor is its own process,
// loads the exported document, types into its own cells and records, for every update it
// receives, the time since it was sent (process.hrtime is the system's monotonic clock, the same
// for every process). Disposable code.
//
// Usage: node relay.mjs <data URL> <structure: blocks | map> <editors> <seconds> <edits per second>
// The data URL is the exported documents' directory, served by `python3 -m http.server`.
import { fork } from "node:child_process";
import { createConnection, createServer } from "node:net";
import process from "node:process";
import { clearInterval, setInterval, setTimeout } from "node:timers";
import { Buffer } from "node:buffer";

import * as Y from "yjs";

const { fetch } = globalThis;

const [, , data, structure = "blocks", editors = "10", seconds = "20", rate = "5"] = process.argv;

/** Frames: length (u32), sender (u8), sent at (u64 nanoseconds), update. */
function frame(sender, update) {
  const out = Buffer.alloc(13 + update.length);
  out.writeUInt32LE(9 + update.length, 0);
  out.writeUInt8(sender, 4);
  out.writeBigUInt64LE(process.hrtime.bigint(), 5);
  out.set(update, 13);
  return out;
}

function frames(socket, onFrame) {
  let pending = Buffer.alloc(0);
  socket.on("data", (chunk) => {
    pending = Buffer.concat([pending, chunk]);
    while (pending.length >= 4 && pending.length >= 4 + pending.readUInt32LE(0)) {
      const length = pending.readUInt32LE(0);
      onFrame(pending.subarray(0, 4 + length));
      pending = pending.subarray(4 + length);
    }
  });
}

async function editor(index, port) {
  const answer = await fetch(`${data}/${structure === "map" ? "map.bin" : "block-0.bin"}`);
  const update = new Uint8Array(await answer.arrayBuffer());
  const doc = new Y.Doc();
  Y.applyUpdate(doc, update);
  const latencies = [];
  const socket = createConnection({ port, host: "127.0.0.1", noDelay: true });
  doc.on("update", (found, origin) => {
    if (origin !== "remote") {
      socket.write(frame(index, found));
    }
  });
  frames(socket, (found) => {
    const sent = found.readBigUInt64LE(5);
    Y.applyUpdate(doc, found.subarray(13), "remote");
    latencies.push(Number(process.hrtime.bigint() - sent) / 1e6);
  });
  socket.on("connect", () => {
    process.send({ ready: index });
  });
  process.on("message", (message) => {
    if (message === "type") {
      let typed = 0;
      const total = Number(seconds) * Number(rate);
      const timer = setInterval(
        () => {
          // Each editor types in its own row of the same block.
          doc
            .getMap("cells")
            .set(`${String(index * 7)}:${String(typed % 50)}`, `typed ${String(typed)}`);
          typed += 1;
          if (typed >= total) {
            clearInterval(timer);
          }
        },
        1000 / Number(rate),
      );
    } else if (message === "report") {
      process.send({ latencies });
      socket.end();
    }
  });
}

function percentile(sorted, fraction) {
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * fraction))];
}

async function relay() {
  const sockets = new Set();
  const server = createServer({ noDelay: true }, (socket) => {
    sockets.add(socket);
    frames(socket, (found) => {
      for (const other of sockets) {
        if (other !== socket) {
          other.write(found);
        }
      }
    });
    socket.on("close", () => sockets.delete(socket));
  });
  await new Promise((resolve) => {
    server.listen(0, "127.0.0.1", resolve);
  });
  const { port } = server.address();
  const children = Array.from({ length: Number(editors) }, (_, index) =>
    fork(import.meta.filename, [data, structure, editors, seconds, rate], {
      env: { ...process.env, S2_EDITOR: String(index), S2_PORT: String(port) },
      execArgv: ["--max-old-space-size=4096"],
    }),
  );
  const loadedAt = process.hrtime.bigint();
  await Promise.all(
    children.map((child) => new Promise((resolve) => child.once("message", resolve))),
  );
  const loadMs = Number(process.hrtime.bigint() - loadedAt) / 1e6;
  for (const child of children) {
    child.send("type");
  }
  await new Promise((resolve) => {
    setTimeout(resolve, (Number(seconds) + 2) * 1000);
  });
  const reports = await Promise.all(
    children.map(
      (child) =>
        new Promise((resolve) => {
          child.once("message", (message) => resolve(message.latencies));
          child.send("report");
        }),
    ),
  );
  const all = reports.flat().sort((a, b) => a - b);
  for (const child of children) {
    child.kill();
  }
  server.close();
  process.stdout.write(
    `${JSON.stringify({
      structure,
      editors: Number(editors),
      edits_per_second_each: Number(rate),
      seconds: Number(seconds),
      editors_loaded_ms: Math.round(loadMs),
      received: all.length,
      latency_ms: {
        p50: percentile(all, 0.5),
        p95: percentile(all, 0.95),
        p99: percentile(all, 0.99),
        max: all.at(-1),
      },
    })}\n`,
  );
}

if (process.env.S2_EDITOR === undefined) {
  await relay();
} else {
  await editor(Number(process.env.S2_EDITOR), Number(process.env.S2_PORT));
}
