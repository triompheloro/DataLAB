// SPDX-License-Identifier: AGPL-3.0-or-later
// The signed-in application: the profile first (sign-in when there is no session), then the
// shell in the user's language, regional format, theme and density.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { setRequestLanguage } from "../data/api.js";
import { connectEvents } from "../data/events.js";
import { ApiError } from "../data/problem.js";
import { useProfile } from "../data/profile.js";
import {
  currentPath,
  goTo,
  onSignedOutPage,
  signInAddress,
  useSession,
} from "../data/session.js";
import { watchConnection } from "../data/watch.js";
import type { Language } from "../i18n/catalogue.js";
import { I18nProvider } from "../i18n/I18nProvider.js";
import { defaultRegion } from "../i18n/regions.js";
import { applyAppearance } from "./appearance.js";
import { Layout } from "./Layout.js";
import { ErrorState } from "./states/ErrorState.js";
import { LoadingState } from "./states/LoadingState.js";
import { OfflineBanner } from "./states/OfflineBanner.js";
import { SignedOut } from "./states/SignedOut.js";

/** Before the profile is read: the browser's language when it is French, otherwise English. */
function browserLanguage(): Language {
  return navigator.language.toLowerCase().startsWith("fr") ? "fr" : "en";
}

export interface ShellProps {
  /** For tests: every text in the pseudo-locale (#85, decision 5). */
  pseudoLocale?: boolean;
}

export function Shell({ pseudoLocale = false }: ShellProps) {
  const client = useQueryClient();
  const session = useSession();
  const signedOut = session === "signedOut" || onSignedOutPage();
  const profile = useProfile(!signedOut);
  const signedIn = profile.data !== undefined;
  const preferences = profile.data?.preferences;
  const language = preferences?.language ?? browserLanguage();
  const region = preferences?.regional_format ?? defaultRegion(language);
  // Sign-in only before the shell has shown: later, a 401 shows the notice of SessionDialogs, so
  // that the user sees where they were (#85, decision 6).
  const noSession =
    profile.data === undefined &&
    profile.error instanceof ApiError &&
    profile.error.problem.status === 401;

  useEffect(() => {
    setRequestLanguage(language);
  }, [language]);
  useEffect(() => {
    if (preferences !== undefined) {
      applyAppearance(preferences);
    }
  }, [preferences]);
  useEffect(() => {
    if (noSession) {
      goTo(signInAddress(currentPath()));
    }
  }, [noSession]);
  useEffect(
    () =>
      watchConnection(() => {
        void client.invalidateQueries();
      }),
    [client],
  );
  useEffect(() => {
    if (!signedIn || signedOut) {
      return undefined;
    }
    return connectEvents(
      {},
      {
        "permission.changed": () => {
          void client.invalidateQueries();
        },
      },
    );
  }, [signedIn, signedOut, client]);

  useEffect(() => {
    if (signedOut) {
      client.clear();
    }
  }, [signedOut, client]);

  let content;
  if (signedOut) {
    content = <SignedOut />;
  } else if (profile.data !== undefined) {
    content = <Layout profile={profile.data} />;
  } else if (profile.error !== null && !noSession) {
    content = (
      <div className="dl-start">
        <OfflineBanner />
        <ErrorState
          error={profile.error}
          onRetry={() => {
            void profile.refetch();
          }}
        />
      </div>
    );
  } else {
    content = (
      <div className="dl-start">
        <LoadingState />
      </div>
    );
  }
  return (
    <I18nProvider language={language} region={region} pseudoLocale={pseudoLocale}>
      {content}
    </I18nProvider>
  );
}
