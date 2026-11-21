// SPDX-License-Identifier: AGPL-3.0-or-later
// The end of the session and the request for a recent sign-in (#85, decision 6).
import { Button, Dialog } from "@datalab/ui";
import { useState } from "react";

import { reauthenticate } from "../../data/profile.js";
import { currentPath, goTo, setSession, signInAddress, useSession } from "../../data/session.js";
import { useI18n } from "../../i18n/context.js";
import { ErrorState } from "./ErrorState.js";

export function SessionDialogs() {
  const { t } = useI18n();
  const session = useSession();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<unknown>(null);
  if (session === "ended") {
    const signIn = () => {
      goTo(signInAddress(currentPath()));
    };
    return (
      <Dialog
        title={t("states.sessionEnded.title")}
        // Nothing works without a session: Escape leaves the notice where it is.
        onClose={() => undefined}
        actions={
          <Button variant="primary" onClick={signIn}>
            {t("states.sessionEnded.signIn")}
          </Button>
        }
      >
        <p>{t("states.sessionEnded.message")}</p>
      </Dialog>
    );
  }
  if (session === "reauthenticate") {
    const cancel = () => {
      setSession("active");
    };
    return (
      <Dialog
        title={t("states.reauthenticate.title")}
        onClose={cancel}
        actions={
          <>
            <Button onClick={cancel}>{t("states.reauthenticate.cancel")}</Button>
            <Button
              variant="primary"
              loading={busy}
              onClick={() => {
                setBusy(true);
                setFailure(null);
                reauthenticate(currentPath()).catch((error: unknown) => {
                  setBusy(false);
                  setFailure(error);
                });
              }}
            >
              {t("states.reauthenticate.signIn")}
            </Button>
          </>
        }
      >
        <p>{t("states.reauthenticate.message")}</p>
        {failure !== null && (
          <ErrorState inline error={failure} fallbackTitle={t("states.reauthenticate.failed")} />
        )}
      </Dialog>
    );
  }
  return null;
}
