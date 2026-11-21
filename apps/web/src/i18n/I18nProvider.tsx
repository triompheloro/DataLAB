// SPDX-License-Identifier: AGPL-3.0-or-later
import { type ReactNode, useEffect, useMemo } from "react";

import { type Language, messages } from "./catalogue.js";
import { I18nContext } from "./context.js";
import { formatter } from "./format.js";
import { translator } from "./translate.js";

export interface I18nProviderProps {
  language: Language;
  region: string;
  /** The pseudo-locale, for tests (#85, decision 5). */
  pseudoLocale?: boolean;
  children: ReactNode;
}

/** Gives the screens their language and regional format; a change applies at once, without
 * reloading (FR-NAV-006). */
export function I18nProvider({
  language,
  region,
  pseudoLocale = false,
  children,
}: I18nProviderProps) {
  const value = useMemo(() => {
    const format = formatter(region, language);
    return {
      language,
      region,
      format,
      t: translator(messages(language, pseudoLocale), language, format),
    };
  }, [language, region, pseudoLocale]);
  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}
