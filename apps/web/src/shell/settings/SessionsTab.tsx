// SPDX-License-Identifier: AGPL-3.0-or-later
// The Sessions tab of the user settings (SCR-SHELL-09; FR-WS-005): where the user is signed in,
// and the revocation of any other session. The current one ends with "Sign out".
import { Badge, Button } from "@datalab/ui";
import { useState } from "react";

import { useI18n } from "../../i18n/context.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import { useRevokeSession, useSessions } from "./settings.js";

export function SessionsTab() {
  const { t, format } = useI18n();
  const sessions = useSessions();
  const revoke = useRevokeSession();
  const [done, setDone] = useState("");
  const now = new Date();

  if (sessions.error !== null) {
    return (
      <ErrorState
        error={sessions.error}
        onRetry={() => {
          void sessions.refetch();
        }}
      />
    );
  }
  if (sessions.data === undefined) {
    return <LoadingState />;
  }
  return (
    <div className="dl-settings__section">
      <p role="status" className="dl-settings__status">
        {done}
      </p>
      {revoke.error !== null && (
        <ErrorState inline error={revoke.error} fallbackTitle={t("settings.sessions.failed")} />
      )}
      <table className="dl-settings__table">
        <caption>{t("settings.sessions.caption")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("settings.sessions.device")}</th>
            <th scope="col">{t("settings.sessions.address")}</th>
            <th scope="col">{t("settings.sessions.started")}</th>
            <th scope="col">{t("settings.sessions.lastActivity")}</th>
            <th scope="col">{t("settings.sessions.actions")}</th>
          </tr>
        </thead>
        <tbody>
          {sessions.data.map((session) => {
            const device = session.user_agent ?? t("settings.sessions.unknownDevice");
            return (
              <tr key={session.id}>
                <td>
                  {device}
                  {session.current && <Badge>{t("settings.sessions.current")}</Badge>}
                  {session.two_factor && <Badge>{t("settings.sessions.twoFactor")}</Badge>}
                </td>
                <td>{session.address ?? t("settings.sessions.unknownAddress")}</td>
                <td>{format.date(new Date(session.created_at))}</td>
                <td>{format.relative(new Date(session.last_activity_at), now)}</td>
                <td>
                  {!session.current && (
                    <Button
                      variant="secondary"
                      loading={revoke.isPending && revoke.variables === session.id}
                      aria-label={t("settings.sessions.revokeOne", { device })}
                      onClick={() => {
                        setDone("");
                        revoke.mutate(session.id, {
                          onSuccess: () => {
                            setDone(t("settings.sessions.revoked", { device }));
                          },
                        });
                      }}
                    >
                      {t("settings.sessions.revoke")}
                    </Button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
