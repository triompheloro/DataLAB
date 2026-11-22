// SPDX-License-Identifier: AGPL-3.0-or-later
// SCR-SHELL-09, the user settings: one tab per section, each at its own address
// (`/settings/profile`, …). Password and two-factor are kept at the identity server: the Security
// tab links to its account pages (#113 for an external provider).
import { Tabs } from "@datalab/ui";
import "./Settings.css";

import { useLocation, useNavigate } from "react-router";

import { useProfile } from "../../data/profile.js";
import { useI18n } from "../../i18n/context.js";
import type { MessageKey } from "../../i18n/catalogue.js";
import { PreferencesForm } from "../PreferencesForm.js";
import { USER_SETTINGS } from "../routes.js";
import { LoadingState } from "../states/LoadingState.js";
import { usePageTitle } from "../usePageTitle.js";
import { ProfileTab } from "./ProfileTab.js";
import { SessionsTab } from "./SessionsTab.js";
import { TokensTab } from "./TokensTab.js";

type Section = (typeof USER_SETTINGS)[number];

/** The bundled identity server's account pages, routed by the gateway. */
export const ACCOUNT_PAGES = "/auth/realms/datalab/account";

const NAMES = new Map<Section, MessageKey>([
  ["profile", "settings.tabs.profile"],
  ["preferences", "settings.tabs.preferences"],
  ["sessions", "settings.tabs.sessions"],
  ["tokens", "settings.tabs.tokens"],
  ["security", "settings.tabs.security"],
]);
const nameOf = (section: Section): MessageKey => NAMES.get(section) ?? "settings.tabs.profile";

function isSection(value: string | undefined): value is Section {
  return USER_SETTINGS.some((section) => section === value);
}

export function UserSettings() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const profile = useProfile().data;
  const last = pathname.split("/").at(-1);
  const section: Section = isSection(last) ? last : "profile";
  usePageTitle(`${t(nameOf(section))} · ${t("settings.title")}`);

  let panel;
  if (profile === undefined) {
    panel = <LoadingState />;
  } else if (section === "profile") {
    panel = <ProfileTab profile={profile} />;
  } else if (section === "preferences") {
    panel = <PreferencesForm profile={profile} />;
  } else if (section === "sessions") {
    panel = <SessionsTab />;
  } else if (section === "tokens") {
    panel = <TokensTab />;
  } else {
    panel = (
      <div className="dl-settings__section">
        <p>{t("settings.security.text")}</p>
        <p>
          <a href={ACCOUNT_PAGES}>{t("settings.security.link")}</a>
        </p>
      </div>
    );
  }
  return (
    <div className="dl-settings">
      <h1>{t("settings.title")}</h1>
      <Tabs
        label={t("settings.title")}
        tabs={USER_SETTINGS.map((id) => ({ id, label: t(nameOf(id)) }))}
        selected={section}
        onChange={(id) => {
          void navigate(`/settings/${id}`);
        }}
      >
        {panel}
      </Tabs>
    </div>
  );
}
