// SPDX-License-Identifier: AGPL-3.0-or-later
// The WebAssembly side of the expression parity test (WP-M2-05, acceptance criterion 4): replays
// the whole conformance corpus (tests/conformance/expression/) and must give the JSON text that
// native Rust wrote to crates/dl-py/tests/fixtures/expression_parity.json, character for
// character [FR-EXPR-001] [FR-EXPR-009].
/// <reference types="node" />
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { beforeAll, describe, expect, it } from "vitest";

import {
  checkExpression,
  functionSignatures,
  initialiseSync,
  parseExpression,
} from "../src/index.js";
// The raw JSON text of the module's own functions is what is compared, so the module is also
// called without the wrapper's parsing.
import {
  checkExpression as rawCheck,
  parseExpression as rawParse,
} from "../../../target/core-wasm/pkg/core.js";

interface Case {
  id: string;
  text: string;
  context: "cell" | "row" | "aggregate";
  owner: string | null;
}

interface ReferenceCase {
  id: string;
  expression: string;
  context: "cell" | "row" | "aggregate";
  dataset: string;
}

const root = join(import.meta.dirname, "..", "..", "..");
const corpus = join(root, "tests", "conformance", "expression");
const fixture = JSON.parse(
  readFileSync(
    join(root, "crates", "dl-py", "tests", "fixtures", "expression_parity.json"),
    "utf8",
  ),
) as { parse: Record<string, string>; check: Record<string, string>; signatures: string };
const parsedResults = new Map(Object.entries(fixture.parse));
const checkedResults = new Map(Object.entries(fixture.check));

const grammar = JSON.parse(readFileSync(join(corpus, "grammar.json"), "utf8")) as {
  trees: { id: string; text: string }[];
  errors: { id: string; text: string }[];
};
const typing = JSON.parse(readFileSync(join(corpus, "typing.json"), "utf8")) as {
  schema: unknown;
  cases: Case[];
};
const reference = JSON.parse(readFileSync(join(corpus, "reference.json"), "utf8")) as {
  schema: unknown;
  cases: ReferenceCase[];
};
const parsed: [string, string][] = [
  ...[...grammar.trees, ...grammar.errors].map((c): [string, string] => [c.id, c.text]),
  ...reference.cases.map((c): [string, string] => [c.id, c.expression]),
];

beforeAll(() => {
  initialiseSync(readFileSync(join(root, "target", "core-wasm", "pkg", "core_bg.wasm")));
});

describe("the WebAssembly build gives the native expression results", () => {
  it("parses every example of the corpus as natively [FR-EXPR-001]", () => {
    expect(parsed.length).toBeGreaterThan(380);
    for (const [id, text] of parsed) {
      expect(rawParse(text), id).toBe(parsedResults.get(id));
    }
  });

  it("type checks every case of the corpus as natively [FR-EXPR-009]", () => {
    const typingSchema = JSON.stringify(typing.schema);
    for (const c of typing.cases) {
      expect(rawCheck(c.text, typingSchema, c.context, c.owner ?? undefined), c.id).toBe(
        checkedResults.get(c.id),
      );
    }
    const referenceSchema = JSON.stringify(reference.schema);
    for (const c of reference.cases) {
      const owner = c.context === "row" ? c.dataset : undefined;
      expect(rawCheck(c.expression, referenceSchema, c.context, owner), c.id).toBe(
        checkedResults.get(c.id),
      );
    }
  });

  it("has the whole corpus in the fixture [FR-EXPR-001]", () => {
    expect(new Set(Object.keys(fixture.parse))).toEqual(new Set(parsed.map(([id]) => id)));
    const ids = [...typing.cases, ...reference.cases].map((c) => c.id);
    expect(new Set(Object.keys(fixture.check))).toEqual(new Set(ids));
  });

  it("lists the native signatures [FR-EXPR-004]", () => {
    const signatures = functionSignatures();
    expect(JSON.stringify(signatures)).toBe(JSON.stringify(JSON.parse(fixture.signatures)));
    expect(signatures.length).toBeGreaterThanOrEqual(150);
  });

  it("types the results of the wrapper [FR-EXPR-009]", () => {
    const failed = parseExpression("1 +");
    expect(failed.ok).toBe(false);
    if (!failed.ok)
      expect(failed.error).toMatchObject({ code: "unexpected_end", start: 3, end: 3 });
    const ok = parseExpression("=SUM(A1:A3)");
    expect(ok.ok && ok.canonical).toBe("SUM(A1:A3)");
    const checked = checkExpression(
      "[Amout]",
      { datasets: [{ name: "Sales", columns: [{ name: "Amount", type: "integer" }] }] },
      "row",
      "Sales",
    );
    expect(checked.type).toBe("any");
    expect(checked.diagnostics[0]?.params).toMatchObject({ column: "Amout", suggestion: "Amount" });
    expect(() => checkExpression("1", {}, "measure" as "row")).toThrow();
  });

  it("counts positions in characters, not in UTF-16 units [FR-EXPR-009]", () => {
    const failed = parseExpression('"é😀" + ?');
    expect(failed.ok).toBe(false);
    if (!failed.ok) expect(failed.error).toMatchObject({ start: 7, end: 8 });
  });
});
