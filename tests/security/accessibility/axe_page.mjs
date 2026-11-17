// SPDX-License-Identifier: AGPL-3.0-or-later
// Runs axe-core on one HTML page read from standard input, in jsdom, and prints the violations
// as JSON. Colour contrast needs a rendering engine: it is checked on the theme's tokens instead
// (tests/security/test_identity_server.py).
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import process from "node:process";
import { JSDOM } from "jsdom";

const require = createRequire(import.meta.url);
const source = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const page = readFileSync(0, "utf8");
const dom = new JSDOM(page, { runScripts: "outside-only", pretendToBeVisual: true });
dom.window.eval(source);
const results = await dom.window.axe.run(dom.window.document, {
  resultTypes: ["violations"],
  rules: { "color-contrast": { enabled: false } },
});
const violations = results.violations.map((item) => ({
  id: item.id,
  impact: item.impact,
  nodes: item.nodes.map((node) => node.target.join(" ")),
}));
process.stdout.write(JSON.stringify(violations));
