// SPDX-License-Identifier: AGPL-3.0-or-later
// Language, regional format, theme and density, saved to the profile with `PATCH /me` and applied
// at once, without reloading (FR-NAV-006, FR-NAV-007; #85, decision 3).
import { Button, Dialog, SegmentedControl, Select } from "@datalab/ui";

import { NetworkError } from "../data/problem.js";

import { type Profile, type ProfileChange, useChangeProfile } from "../data/profile.js";
import { LANGUAGES } from "../i18n/catalogue.js";
import { useI18n } from "../i18n/context.js";
import { defaultRegion, regionName, REGIONS } from "../i18n/regions.js";
import { ErrorState } from "./states/ErrorState.js";

export interface PreferencesDialogProps {
  profile: Profile;
  onClose: () => void;
}

/** A date the example shows: fixed, so that it says only how dates are written. */
const EXAMPLE_DATE = new Date(Date.UTC(2026, 2, 31, 12));

export function PreferencesDialog({ profile, onClose }: PreferencesDialogProps) {
  const { t, language, format } = useI18n();
  const change = useChangeProfile();
  const save = (value: ProfileChange) => {
    change.mutate(value);
  };
  const preferences = profile.preferences;
  return (
    <Dialog
      title={t("shell.preferences.title")}
      onClose={onClose}
      actions={<Button onClick={onClose}>{t("shell.preferences.close")}</Button>}
    >
      <div className="dl-preferences">
        {change.isError && !(change.error instanceof NetworkError) && (
          <ErrorState
            inline
            error={change.error}
            fallbackTitle={t("shell.preferences.saveFailed")}
          />
        )}
        <Select
          label={t("shell.preferences.language")}
          value={language}
          options={LANGUAGES.map((value) => ({
            value,
            label: value === "fr" ? t("shell.languages.fr") : t("shell.languages.en"),
          }))}
          onChange={(value) => {
            if (value === "en" || value === "fr") {
              save({ language: value });
            }
          }}
        />
        <Select
          label={t("shell.preferences.region")}
          value={preferences.regional_format ?? defaultRegion(language)}
          searchable
          description={t("shell.preferences.regionExample", {
            number: format.number(1234567.89, { decimals: 2 }),
            date: format.date(EXAMPLE_DATE),
          })}
          options={REGIONS.map((value) => ({ value, label: regionName(value, language) }))}
          onChange={(value) => {
            save({ regional_format: value });
          }}
        />
        <SegmentedControl
          label={t("shell.preferences.theme")}
          value={preferences.theme ?? "system"}
          options={[
            { value: "system", label: t("shell.preferences.themeSystem") },
            { value: "light", label: t("shell.preferences.themeLight"), icon: "theme-light" },
            { value: "dark", label: t("shell.preferences.themeDark"), icon: "theme-dark" },
          ]}
          onChange={(value) => {
            if (value === "system" || value === "light" || value === "dark") {
              save({ theme: value });
            }
          }}
        />
        <SegmentedControl
          label={t("shell.preferences.density")}
          value={preferences.density ?? "compact"}
          options={[
            { value: "compact", label: t("shell.preferences.densityCompact") },
            { value: "comfortable", label: t("shell.preferences.densityComfortable") },
          ]}
          onChange={(value) => {
            if (value === "compact" || value === "comfortable") {
              save({ density: value });
            }
          }}
        />
      </div>
    </Dialog>
  );
}
