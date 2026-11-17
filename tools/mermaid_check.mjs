// SPDX-License-Identifier: AGPL-3.0-or-later
// Parses Mermaid diagrams with the Mermaid library (ci-cd.md, "Specification" check).
// Input on stdin: JSON list of {location, source}. Prints one line per diagram that does not
// parse and exits 1 if there is any.
import { JSDOM } from "jsdom";

const dom = new JSDOM("<!doctype html><body></body>");
// Mermaid's sanitiser expects a browser; jsdom stands in for it. No diagram is rendered.
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.DOMParser = dom.window.DOMParser;
globalThis.Element = dom.window.Element;

const { default: mermaid } = await import("mermaid");
mermaid.initialize({ startOnLoad: false });

const chunks = [];
for await (const chunk of process.stdin) {
  chunks.push(chunk);
}
const diagrams = JSON.parse(Buffer.concat(chunks).toString("utf8"));

let failures = 0;
for (const { location, source } of diagrams) {
  try {
    await mermaid.parse(source);
  } catch (error) {
    failures += 1;
    const message = String(error instanceof Error ? error.message : error).split("\n")[0];
    console.log(`${location}: Mermaid diagram does not parse: ${message}`);
  }
}
process.exitCode = failures > 0 ? 1 : 0;
