// SPDX-License-Identifier: AGPL-3.0-or-later
// The tokens and their contrast (WP-M1-15, acceptance criteria 3 and 5; #77, decisions 3 and 9).
import { describe, expect, it } from "vitest";

import { measure, PAIRS, ratio } from "../src/contrast.js";
import { TOKENS } from "../src/tokens.js";

describe("contrast", () => {
  it("computes the WCAG ratio [NFR-USE-002]", () => {
    expect(ratio("#000000", "#FFFFFF")).toBeCloseTo(21, 5);
    expect(ratio("#FFFFFF", "#FFFFFF")).toBe(1);
    expect(ratio("#767676", "#FFFFFF")).toBeCloseTo(4.54, 2);
    expect(() => ratio("red", "#FFFFFF")).toThrow("#rrggbb");
  });

  it.each(["light", "dark"] as const)(
    "every text and background pair meets AA in the %s theme [NFR-USE-002] [FR-NAV-007]",
    (theme) => {
      const failing = measure(theme).filter((row) => !row.passes);
      expect(failing).toEqual([]);
    },
  );

  it("measures every text colour on every background, both themes [NFR-USE-002]", () => {
    expect(PAIRS.filter((pair) => pair.need === "text")).toHaveLength(37);
    expect(measure("dark")).toHaveLength(PAIRS.length);
  });
});

describe("tokens", () => {
  it("every colour has a light and a dark value [FR-NAV-007]", () => {
    for (const entry of Object.values(TOKENS.colour)) {
      expect(entry.light).toMatch(/^#[0-9A-F]{6}$/);
      expect(entry.dark).toMatch(/^#[0-9A-F]{6}$/);
    }
  });

  it("sizes are in rem so that the browser's text size applies [NFR-USE-002]", () => {
    for (const [size, line] of Object.values(TOKENS.text)) {
      expect(size).toMatch(/rem$/);
      expect(line).toMatch(/rem$/);
    }
    for (const value of [...Object.values(TOKENS.space), ...Object.values(TOKENS.radius)]) {
      expect(value).toMatch(/rem$/);
    }
  });
});
