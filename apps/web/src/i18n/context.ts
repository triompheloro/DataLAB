// SPDX-License-Identifier: AGPL-3.0-or-later
import { createContext, useContext } from "react";

import type { Language } from "./catalogue.js";
import type { Formatter } from "./format.js";
import type { Translate } from "./translate.js";

export interface I18n {
  language: Language;
  region: string;
  t: Translate;
  format: Formatter;
}

export const I18nContext = createContext<I18n | null>(null);

/** The translation and formatting functions of the user's language and regional format. */
export function useI18n(): I18n {
  const found = useContext(I18nContext);
  if (found === null) {
    throw new Error("useI18n outside I18nProvider");
  }
  return found;
}
