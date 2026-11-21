// SPDX-License-Identifier: AGPL-3.0-or-later
// Regional formats offered to the user (FR-NAV-006; #85, decision 3).
import type { Language } from "./catalogue.js";

export const REGIONS = [
  "en-GB",
  "en-US",
  "fr-FR",
  "fr-BE",
  "fr-CH",
  "fr-CA",
  "de-DE",
  "de-CH",
  "es-ES",
  "it-IT",
  "nl-NL",
] as const;

/** The regional format a user has before choosing one: that of their language. */
export function defaultRegion(language: Language): string {
  return language === "fr" ? "fr-FR" : "en-GB";
}

/** A regional format by name, in the interface language: "French (Switzerland)". */
export function regionName(region: string, language: Language): string {
  try {
    return (
      new Intl.DisplayNames([language], { type: "language", languageDisplay: "standard" }).of(
        region,
      ) ?? region
    );
  } catch {
    return region;
  }
}
