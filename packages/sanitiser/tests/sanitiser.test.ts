// SPDX-License-Identifier: AGPL-3.0-or-later
// The browser's sanitiser against the same corpus and formatting cases as the API's
// (tests/security/test_sanitiser.py; WP-M1-14 part c; NFR-SEC-010, T-API-10).
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { JSDOM } from "jsdom";
import { describe, expect, it } from "vitest";

import { createSanitiser, keeps } from "../src/index.js";
import { RULES } from "../src/rules.js";

const fixtures = join(import.meta.dirname, "..", "..", "..", "tests", "security", "fixtures");
const { window } = new JSDOM("");
const sanitiser = createSanitiser(window);
const tags = new Set<string>(RULES.tags);

function payloads(): string[] {
  // The files of the corpus, named one by one (tests/security/fixtures/xss).
  return [
    readFileSync(join(fixtures, "xss", "BRUTELOGIC-XSS-STRINGS.txt"), "utf8"),
    readFileSync(join(fixtures, "xss", "IntrudersXSS.txt"), "utf8"),
    readFileSync(join(fixtures, "xss", "JHADDIX_XSS.txt"), "utf8"),
    readFileSync(join(fixtures, "xss", "MarioXSSVectors.txt"), "utf8"),
    readFileSync(join(fixtures, "xss", "RSNAKE_XSS.txt"), "utf8"),
    readFileSync(join(fixtures, "xss", "XSS_Polyglots.txt"), "utf8"),
    readFileSync(join(fixtures, "xss", "xss_payloads_quick.txt"), "utf8"),
  ]
    .flatMap((text) => text.split("\n"))
    .filter((line) => line.trim() !== "");
}

/** Every element, attribute or comment outside the allow-list, as the browser parses `text`. */
function faults(text: string): string[] {
  const template = window.document.createElement("template");
  template.innerHTML = text;
  const found: string[] = [];
  const walker = window.document.createTreeWalker(template.content, 0x81); // elements, comments
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
    if (node.nodeType === 8) {
      found.push("comment");
      continue;
    }
    const element = node as Element;
    const tag = element.localName;
    if (!tags.has(tag) || element.namespaceURI !== "http://www.w3.org/1999/xhtml") {
      found.push(`element ${tag}`);
    }
    for (const attribute of Array.from(element.attributes)) {
      const rel = tag === "a" && attribute.name === "rel" && attribute.value === RULES.link_rel;
      if (!rel && !keeps(tag, attribute.name, attribute.value)) {
        found.push(`attribute ${tag}.${attribute.name}=${attribute.value}`);
      }
    }
  }
  return found;
}

describe("sanitiser", () => {
  it("neutralises every payload of the corpus (NFR-SEC-010)", () => {
    const corpus = payloads();
    expect(corpus.length).toBeGreaterThan(700);
    const failing = corpus
      .map(
        (payload) =>
          [
            payload,
            [...faults(sanitiser.html(payload)), ...faults(sanitiser.markdown(payload))],
          ] as const,
      )
      .filter(([, problems]) => problems.length > 0);
    expect(failing).toEqual([]);
  });

  const cases = JSON.parse(readFileSync(join(fixtures, "sanitiser-formatting.json"), "utf8")) as {
    name: string;
    kind: string;
    input: string;
    output: string;
  }[];
  it.each(cases)("keeps the allowed formatting: $name", ({ kind, input, output }) => {
    const clean = kind === "markdown" ? sanitiser.markdown : sanitiser.html;
    expect(clean(input).trim()).toBe(output);
  });

  it.each([
    ['<a href="javascript:alert(1)">x</a>', '<a rel="noopener noreferrer">x</a>'],
    ['<a href="//evil.example">x</a>', '<a rel="noopener noreferrer">x</a>'],
    ['<img src="https://tracker.example/p.gif">', "<img>"],
    ["<script>alert(1)</script>kept", "kept"],
    ["<svg><a href='/'>in svg</a></svg>after", "after"],
    ['<p lang="en" onclick="x">t</p>', "<p>t</p>"],
  ])("follows the rules for %s", (given, expected) => {
    expect(sanitiser.html(given)).toBe(expected);
  });
});
