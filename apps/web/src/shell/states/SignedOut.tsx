// SPDX-License-Identifier: AGPL-3.0-or-later
// After sign-out: the shell and the user's data are gone; signing in again is the user's choice.
import { Button } from "@datalab/ui";

import { goTo, signInAddress } from "../../data/session.js";
import { useI18n } from "../../i18n/context.js";
import { usePageTitle } from "../usePageTitle.js";

export function SignedOut() {
  const { t } = useI18n();
  const title = t("states.signedOut.title");
  usePageTitle(title);
  return (
    <main className="dl-start">
      <section className="dl-state" aria-labelledby="dl-signed-out">
        <h1 id="dl-signed-out" className="dl-state__title">
          {title}
        </h1>
        <p className="dl-state__message">{t("states.signedOut.message")}</p>
        <Button
          variant="primary"
          onClick={() => {
            goTo(signInAddress("/"));
          }}
        >
          {t("states.signedOut.signIn")}
        </Button>
      </section>
    </main>
  );
}
