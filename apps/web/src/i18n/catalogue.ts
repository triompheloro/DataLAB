// SPDX-License-Identifier: AGPL-3.0-or-later
// The translation catalogues (conventions.md, "User-facing text"; NFR-USE-004; #85, decisions 2,
// 4 and 5). Keys are `area.screen.element`; a message with plural forms is an object with one
// entry per `Intl.PluralRules` category, `other` always present.
import en from "./en.json";
import fr from "./fr.json";
import { pseudo } from "./pseudo.js";

export type Language = "en" | "fr";
export const LANGUAGES: readonly Language[] = ["en", "fr"];

type Plural = Readonly<Partial<Record<Intl.LDMLPluralRule, string>>> & { readonly other: string };
type Leaves<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string
    ? `${P}${K}`
    : T[K] extends { other: string }
      ? `${P}${K}`
      : Leaves<T[K], `${P}${K}.`>;
}[keyof T & string];

/** A key of the catalogues: the type checker refuses a key that does not exist. */
export type MessageKey = Leaves<typeof en>;
export type Message = string | Plural;

function isPlural(value: unknown): value is Plural {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as { other?: unknown }).other === "string"
  );
}

/** The catalogue as a map from each key to its message. */
function flatten(
  tree: unknown,
  prefix = "",
  into = new Map<string, Message>(),
): Map<string, Message> {
  if (typeof tree === "string" || isPlural(tree)) {
    into.set(prefix, tree);
    return into;
  }
  if (typeof tree === "object" && tree !== null) {
    for (const [name, value] of Object.entries(tree)) {
      flatten(value, prefix === "" ? name : `${prefix}.${name}`, into);
    }
  }
  return into;
}

const CATALOGUES = new Map<Language, Map<string, Message>>([
  ["en", flatten(en)],
  ["fr", flatten(fr)],
]);

/** The messages of a language; with `pseudoLocale`, the English ones made long and accented, to
 * find truncation and text outside the catalogues. */
export function messages(language: Language, pseudoLocale = false): Map<string, Message> {
  const found = CATALOGUES.get(language) ?? new Map<string, Message>();
  if (!pseudoLocale) {
    return found;
  }
  const english = CATALOGUES.get("en") ?? new Map<string, Message>();
  return new Map(
    [...english].map(([key, message]) => [
      key,
      typeof message === "string"
        ? pseudo(message)
        : (Object.fromEntries(
            Object.entries(message).map(([form, text]) => [form, pseudo(text)]),
          ) as Plural),
    ]),
  );
}
