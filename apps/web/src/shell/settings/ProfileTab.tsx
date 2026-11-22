// SPDX-License-Identifier: AGPL-3.0-or-later
// The Profile tab of the user settings (SCR-SHELL-09): the display name, saved with `PATCH /me`.
// The email address comes from the identity server and is shown, not changed, here.
import { Button, Input } from "@datalab/ui";
import { useState } from "react";

import { type Profile, useChangeProfile } from "../../data/profile.js";
import { useI18n } from "../../i18n/context.js";
import { ErrorState } from "../states/ErrorState.js";

/** `PATCH /me` takes a display name of 1 to 200 characters. */
const LONGEST = 200;

export function ProfileTab({ profile }: { profile: Profile }) {
  const { t } = useI18n();
  const change = useChangeProfile();
  const [name, setName] = useState(profile.display_name);
  const [tried, setTried] = useState(false);
  const message = tried && name.trim() === "" ? t("settings.profile.nameRequired") : undefined;
  return (
    <form
      className="dl-settings__form"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (name.trim() !== "") {
          change.mutate({ display_name: name.trim() });
        }
      }}
    >
      {change.error !== null && (
        <ErrorState inline error={change.error} fallbackTitle={t("settings.profile.failed")} />
      )}
      <Input
        label={t("settings.profile.name")}
        value={name}
        maxLength={LONGEST}
        onChange={(value) => {
          setName(value);
          change.reset();
        }}
        {...(message === undefined ? {} : { message })}
      />
      <Input
        label={t("settings.profile.email")}
        description={t("settings.profile.emailHelp")}
        value={profile.email}
        readOnly
        onChange={() => undefined}
      />
      <div className="dl-settings__actions">
        <Button type="submit" variant="primary" loading={change.isPending}>
          {t("settings.profile.save")}
        </Button>
      </div>
      <p role="status" className="dl-settings__status">
        {change.isSuccess ? t("settings.profile.saved") : ""}
      </p>
    </form>
  );
}
