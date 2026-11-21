// SPDX-License-Identifier: AGPL-3.0-or-later
// The top bar (information-architecture.md, "Application shell"): logo to Home, global search,
// help, notifications and the user menu; under 768 px, the button that opens the navigation.
import { IconButton, Input } from "@datalab/ui";
import { type Ref, useState } from "react";
import { Link, useNavigate } from "react-router";

import type { Profile } from "../data/profile.js";
import { useI18n } from "../i18n/context.js";
import { NotificationEntry } from "./NotificationEntry.js";
import { UserMenu } from "./UserMenu.js";

export interface TopBarProps {
  profile: Profile;
  searchRef: Ref<HTMLInputElement>;
  onHelp: () => void;
  onPreferences: () => void;
  onError: (error: unknown) => void;
  /** Under 768 px: the drawer's button. */
  drawer?: { open: boolean; controls: string; onOpen: () => void; ref: Ref<HTMLButtonElement> };
}

export function TopBar({
  profile,
  searchRef,
  onHelp,
  onPreferences,
  onError,
  drawer,
}: TopBarProps) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  return (
    <header className="dl-top">
      {drawer !== undefined && (
        <IconButton
          ref={drawer.ref}
          variant="ghost"
          icon="menu"
          label={t("shell.openNavigation")}
          aria-expanded={drawer.open}
          aria-controls={drawer.controls}
          onClick={drawer.onOpen}
        />
      )}
      <Link to="/" className="dl-top__logo">
        {t("shell.product")}
      </Link>
      <form
        role="search"
        className="dl-top__search"
        onSubmit={(event) => {
          event.preventDefault();
          const text = query.trim();
          if (text !== "") {
            void navigate(`/search?${new URLSearchParams({ q: text }).toString()}`);
          }
        }}
      >
        <Input
          ref={searchRef}
          type="search"
          label={t("shell.search.label")}
          placeholder={t("shell.search.placeholder")}
          value={query}
          onChange={setQuery}
        />
      </form>
      <div className="dl-top__actions">
        <IconButton variant="ghost" icon="help" label={t("shell.help")} onClick={onHelp} />
        <NotificationEntry />
        <UserMenu profile={profile} onPreferences={onPreferences} onError={onError} />
      </div>
    </header>
  );
}
