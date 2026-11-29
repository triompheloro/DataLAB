// SPDX-License-Identifier: AGPL-3.0-or-later
// The WebAssembly side of the cross-target test (WP-M1-35, #155 decision 6): replays the cases
// native Rust wrote to crates/dl-py/tests/fixtures/cross_target.json and must give the same
// materialised bytes and the same refusals [FR-COLLAB-003].
/// <reference types="node" />
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { beforeAll, describe, expect, it } from "vitest";

import {
  DocumentError,
  type StoredDocument,
  create,
  diff,
  initialiseSync,
  kinds,
  materialise,
  replace,
  validate,
} from "../src/index.js";

interface Fixture {
  kind: string;
  base: string;
  documents: {
    name: string;
    materialised: string;
    stored: { root: string; blocks: { path: string; index: number; state: string }[] };
  }[];
  updates: {
    name: string;
    block: { path: string; index: number } | null;
    update: string;
    problem: unknown;
  }[];
  refused: { name: string; kind: string; root: string; problem: unknown }[];
  replacements: {
    name: string;
    from: string;
    content: string;
    client: number;
    update: string | null;
    problem: unknown;
  }[];
  diffs: { name: string; a: string; b: string; changes: string | null; problem: unknown }[];
}

const root = join(import.meta.dirname, "..", "..", "..");
const fixture = JSON.parse(
  readFileSync(join(root, "crates", "dl-py", "tests", "fixtures", "cross_target.json"), "utf8"),
) as Fixture;
const documents = new Map(fixture.documents.map((document) => [document.name, document]));
const encoder = new TextEncoder();

function bytes(hex: string): Uint8Array {
  return Uint8Array.from(hex.match(/../g) ?? [], (pair) => Number.parseInt(pair, 16));
}

function stored(name: string): StoredDocument {
  const document = documents.get(name);
  if (document === undefined) throw new Error(`no document ${name}`);
  return {
    root: bytes(document.stored.root),
    blocks: document.stored.blocks.map((b) => ({ ...b, state: bytes(b.state) })),
  };
}

beforeAll(() => {
  initialiseSync(readFileSync(join(root, "target", "core-wasm", "pkg", "core_bg.wasm")));
});

describe("the WebAssembly build gives the native results", () => {
  it("materialises every document to the native bytes [FR-COLLAB-003]", () => {
    for (const document of fixture.documents) {
      const content = materialise(fixture.kind, stored(document.name));
      expect(content, document.name).toEqual(encoder.encode(document.materialised));
    }
  });

  it("accepts or refuses every update as natively [FR-COLLAB-003]", () => {
    for (const update of fixture.updates) {
      const verdict = validate(
        fixture.kind,
        stored(fixture.base),
        bytes(update.update),
        update.block ?? undefined,
      );
      expect(verdict, update.name).toEqual(update.problem);
    }
  });

  it("refuses every refused document as natively [FR-COLLAB-003]", () => {
    for (const refused of fixture.refused) {
      let thrown: unknown;
      try {
        materialise(refused.kind, { root: bytes(refused.root), blocks: [] });
      } catch (error) {
        thrown = error;
      }
      expect(thrown, refused.name).toBeInstanceOf(DocumentError);
      expect((thrown as DocumentError).problem, refused.name).toEqual(refused.problem);
    }
  });

  it("creates the native empty document [FR-COLLAB-003]", () => {
    const created = create(fixture.kind, 7n);
    expect(materialise(fixture.kind, { root: created, blocks: [] })).toEqual(
      encoder.encode(documents.get("empty")?.materialised),
    );
    expect(kinds()).toEqual([fixture.kind]);
    expect(() => create("nope", 7n)).toThrow(DocumentError);
  });

  it("writes the native update for every replacement [FR-VER-002]", () => {
    for (const replacement of fixture.replacements) {
      const content = encoder.encode(replacement.content);
      const client = BigInt(replacement.client);
      if (replacement.problem !== null) {
        let thrown: unknown;
        try {
          replace(fixture.kind, stored(replacement.from), content, client);
        } catch (error) {
          thrown = error;
        }
        expect(thrown, replacement.name).toBeInstanceOf(DocumentError);
        expect((thrown as DocumentError).problem, replacement.name).toEqual(replacement.problem);
      } else {
        const update = replace(fixture.kind, stored(replacement.from), content, client);
        expect(update, replacement.name).toEqual(bytes(replacement.update ?? ""));
      }
    }
  });

  it("lists the native differences for every comparison [FR-VER-002]", () => {
    for (const comparison of fixture.diffs) {
      const a = encoder.encode(comparison.a);
      const b = encoder.encode(comparison.b);
      if (comparison.problem !== null) {
        let thrown: unknown;
        try {
          diff(fixture.kind, a, b);
        } catch (error) {
          thrown = error;
        }
        expect(thrown, comparison.name).toBeInstanceOf(DocumentError);
        expect((thrown as DocumentError).problem, comparison.name).toEqual(comparison.problem);
      } else {
        expect(diff(fixture.kind, a, b), comparison.name).toEqual(
          JSON.parse(comparison.changes ?? "null"),
        );
      }
    }
  });
});
