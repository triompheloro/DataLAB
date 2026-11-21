// SPDX-License-Identifier: AGPL-3.0-or-later
// Theme and density on the root element, as the design system reads them (design-system.md,
// "Density"; FR-NAV-007).
import type { Profile } from "../data/profile.js";

export function applyAppearance(preferences: Profile["preferences"]): void {
  const root = document.documentElement;
  const theme = preferences.theme ?? "system";
  if (theme === "system") {
    delete root.dataset.theme;
  } else {
    root.dataset.theme = theme;
  }
  if (preferences.density === "comfortable") {
    root.dataset.density = "comfortable";
  } else {
    delete root.dataset.density;
  }
}
