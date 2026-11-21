// SPDX-License-Identifier: AGPL-3.0-or-later
// Unknown addresses and objects the user may not see look the same (WP-M1-16, "Scope"; #85,
// decision 8): nothing tells whether the object exists.
import { EmptyState } from "@datalab/ui";
import { useNavigate } from "react-router";

import { useI18n } from "../../i18n/context.js";
import { usePageTitle } from "../usePageTitle.js";

export function NotFound() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const title = t("states.notFound.title");
  usePageTitle(title);
  return (
    <section className="dl-state" aria-labelledby="dl-not-found">
      <h1 id="dl-not-found" className="dl-state__title">
        {title}
      </h1>
      <EmptyState
        icon="search"
        message={t("states.notFound.message")}
        action={{
          label: t("states.notFound.home"),
          icon: "home",
          onClick: () => {
            void navigate("/");
          },
        }}
      />
    </section>
  );
}
