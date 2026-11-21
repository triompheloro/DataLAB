// SPDX-License-Identifier: AGPL-3.0-or-later
import { Banner } from "@datalab/ui";

import { useOnline } from "../../data/connection.js";
import { useI18n } from "../../i18n/context.js";

/** Shown while the server cannot be reached; it goes away by itself (NFR-REL-007). */
export function OfflineBanner() {
  const { t } = useI18n();
  const online = useOnline();
  return (
    <div aria-live="polite">{!online && <Banner kind="warning">{t("states.offline")}</Banner>}</div>
  );
}
