// SPDX-License-Identifier: AGPL-3.0-or-later
// Language, regional format, theme and density, saved to the profile with `PATCH /me` and applied
// at once, without reloading (FR-NAV-006, FR-NAV-007; #85, decision 3). The same form is the
// Preferences tab of the user settings (SCR-SHELL-09).
import { Button, Dialog } from "@datalab/ui";

import type { Profile } from "../data/profile.js";
import { useI18n } from "../i18n/context.js";
import { PreferencesForm } from "./PreferencesForm.js";

export interface PreferencesDialogProps {
  profile: Profile;
  onClose: () => void;
}

export function PreferencesDialog({ profile, onClose }: PreferencesDialogProps) {
  const { t } = useI18n();
  return (
    <Dialog
      title={t("shell.preferences.title")}
      onClose={onClose}
      actions={<Button onClick={onClose}>{t("shell.preferences.close")}</Button>}
    >
      <PreferencesForm profile={profile} />
    </Dialog>
  );
}
