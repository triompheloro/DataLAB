// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect } from "react";

import { useI18n } from "../../i18n/context.js";

/** The browser tab's title: the document's, then the product's (WCAG 2.4.2). */
export function usePageTitle(page: string): void {
  const { t } = useI18n();
  const title = t("titles.page", { page });
  useEffect(() => {
    document.title = title;
  }, [title]);
}
