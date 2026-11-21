// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";

import { type Message, messages } from "../src/i18n/catalogue.js";
import en from "../src/i18n/en.json";
import { formatter } from "../src/i18n/format.js";
import fr from "../src/i18n/fr.json";
import { pseudo } from "../src/i18n/pseudo.js";
import { defaultRegion, regionName, REGIONS } from "../src/i18n/regions.js";
import { type Translate, translator, type Values } from "../src/i18n/translate.js";

/** A translate function over a test catalogue, whose keys are not the application's. */
function loose(t: Translate): (key: string, values?: Values) => string {
  return t as unknown as (key: string, values?: Values) => string;
}

const NARROW_SPACE = "\u202f";
const NO_BREAK_SPACE = "\u00a0";

describe("translation", () => {
  it("gives every key in English and in French [NFR-USE-004]", () => {
    const english = [...messages("en").keys()].sort();
    expect(english.length).toBeGreaterThan(20);
    expect([...messages("fr").keys()].sort()).toEqual(english);
    expect(en.shell.home).toBe("Home");
    expect(fr.shell.home).toBe("Accueil");
  });

  it("fills values, formats numbers by the regional format, and picks plural forms [NFR-USE-004]", () => {
    const catalogue = new Map<string, Message>([
      ["a.count", { one: "{count} row", other: "{count} rows" }],
      ["a.hello", "Hello {name}"],
    ]);
    const english = loose(translator(catalogue, "en", formatter("en-US", "en")));
    expect(english("a.count", { count: 1 })).toBe("1 row");
    expect(english("a.count", { count: 12500 })).toBe("12,500 rows");
    expect(english("a.hello", { name: "Amina" })).toBe("Hello Amina");
    const french = loose(
      translator(
        new Map([
          ["a.count", { one: "{count} ligne", many: "{count} de lignes", other: "{count} lignes" }],
        ]),
        "fr",
        formatter("fr-FR", "fr"),
      ),
    );
    expect(french("a.count", { count: 1.5 })).toBe("1,5 ligne");
    expect(french("a.count", { count: 2 })).toBe("2 lignes");
    expect(french("a.count", { count: 1_000_000 })).toBe(
      `1${NARROW_SPACE}000${NARROW_SPACE}000 de lignes`,
    );
  });

  it("shows a missing key as itself, never as an empty text [NFR-USE-004]", () => {
    const t = translator(new Map(), "en", formatter("en-GB", "en"));
    expect(t("shell.home")).toBe("shell.home");
  });
});

describe("regional format", () => {
  const moment = new Date(Date.UTC(2026, 2, 31, 14, 5));

  it("writes numbers, percentages and currencies by the chosen region [FR-NAV-006] [NFR-USE-004]", () => {
    expect(formatter("en-US", "en").number(1234567.891, { decimals: 2 })).toBe("1,234,567.89");
    expect(formatter("fr-FR", "fr").number(1234567.891, { decimals: 2 })).toBe(
      `1${NARROW_SPACE}234${NARROW_SPACE}567,89`,
    );
    expect(formatter("de-CH", "en").number(1234567.5, { decimals: 1 })).toBe("1'234'567.5");
    expect(formatter("en-GB", "en").percent(0.256, { decimals: 1 })).toBe("25.6%");
    expect(formatter("en-US", "en").currency(1234.5, "EUR")).toBe("€1,234.50");
    expect(formatter("fr-FR", "fr").currency(1234.5, "EUR")).toBe(
      `1${NARROW_SPACE}234,50${NO_BREAK_SPACE}€`,
    );
  });

  it("writes dates and times by the chosen region, in the language for words [FR-NAV-006]", () => {
    expect(formatter("en-US", "en").date(moment)).toMatch(/^Mar 31, 2026$/u);
    expect(formatter("en-GB", "en").date(moment)).toBe("31 Mar 2026");
    expect(formatter("fr-FR", "fr").date(moment)).toBe("31 mars 2026");
    expect(
      formatter("en-GB", "en").relative(new Date(moment.getTime() - 2 * 3600_000), moment),
    ).toBe("2 hr. ago");
    expect(formatter("fr-FR", "fr").relative(new Date(moment.getTime() + 86_400_000), moment)).toBe(
      "demain",
    );
  });

  it("starts from the language's region, and names the regions in the interface language [FR-NAV-006]", () => {
    expect(defaultRegion("en")).toBe("en-GB");
    expect(defaultRegion("fr")).toBe("fr-FR");
    expect(REGIONS).toContain("fr-CH");
    expect(regionName("fr-CH", "fr")).toBe("français (Suisse)");
    expect(regionName("fr-CH", "en")).toBe("French (Switzerland)");
  });
});

describe("pseudo-locale", () => {
  it("accents and lengthens text, keeps placeholders, and brackets it [NFR-USE-004]", () => {
    expect(pseudo("Home")).toBe("[Ĥöɱé··]");
    expect(pseudo("Reference: {reference}")).toMatch(/^\[Ŕéƒéŕéñçé: \{reference\}·+\]$/u);
    const all = messages("en", true);
    expect(all.get("shell.home")).toBe("[Ĥöɱé··]");
    expect([...all.keys()]).toEqual([...messages("en").keys()]);
  });
});
