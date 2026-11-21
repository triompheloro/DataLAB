// SPDX-License-Identifier: AGPL-3.0-or-later
// The user menu of the top bar: settings, language, theme and density, sign out.
import { MenuButton } from "@datalab/ui";
import { useNavigate } from "react-router";

import { type Profile, signOut } from "../data/profile.js";
import { useI18n } from "../i18n/context.js";

export interface UserMenuProps {
  profile: Profile;
  onPreferences: () => void;
  /** A sign-out that failed, to show with its reference. */
  onError: (error: unknown) => void;
}

export function UserMenu({ profile, onPreferences, onError }: UserMenuProps) {
  const { t } = useI18n();
  const navigate = useNavigate();
  return (
    <MenuButton
      variant="ghost"
      label={profile.display_name}
      items={[
        { id: "settings", label: t("shell.user.settings"), icon: "settings" },
        { id: "preferences", label: t("shell.user.preferences"), icon: "theme-light" },
        { id: "separator", separator: true },
        { id: "sign-out", label: t("shell.user.signOut"), icon: "sign-out" },
      ]}
      onSelect={(id) => {
        if (id === "settings") {
          void navigate("/settings/profile");
        } else if (id === "preferences") {
          onPreferences();
        } else if (id === "sign-out") {
          signOut().catch(onError);
        }
      }}
    />
  );
}
