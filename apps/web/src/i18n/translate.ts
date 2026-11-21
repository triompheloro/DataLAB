// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Language, Message, MessageKey } from "./catalogue.js";
import type { Formatter } from "./format.js";

export type Values = Readonly<Record<string, string | number>>;
export type Translate = (key: MessageKey, values?: Values) => string;

/** The translate function of a language. `{name}` takes a value; a number is formatted by the
 * regional format; a message with plural forms picks its form by `count`. A key missing from
 * the catalogue shows as itself: the build refuses it, so this never reaches a user. */
export function translator(
  catalogue: ReadonlyMap<string, Message>,
  language: Language,
  format: Formatter,
): Translate {
  const plural = new Intl.PluralRules(language);
  return (key, values = {}) => {
    const message = catalogue.get(key);
    if (message === undefined) {
      return key;
    }
    let text: string;
    if (typeof message === "string") {
      text = message;
    } else {
      const count = values.count;
      const form = typeof count === "number" ? plural.select(count) : "other";
      text = new Map(Object.entries(message)).get(form) ?? message.other;
    }
    const given = new Map(Object.entries(values));
    return text.replace(/\{(\w+)\}/gu, (whole, name: string) => {
      const value = given.get(name);
      if (value === undefined) {
        return whole;
      }
      return typeof value === "number" ? format.number(value) : value;
    });
  };
}
