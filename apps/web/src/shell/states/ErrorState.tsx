// SPDX-License-Identifier: AGPL-3.0-or-later
// An error in words: what happened, what to do, and the reference to quote (NFR-REL-007;
// README.md, "Rules that apply to every screen", 1; #85, decision 9).
import { Button, Icon } from "@datalab/ui";
import { useState } from "react";

import { ApiError } from "../../data/problem.js";
import { useI18n } from "../../i18n/context.js";

export interface ErrorStateProps {
  error: unknown;
  onRetry?: () => void;
}

export function ErrorState({ error, onRetry }: ErrorStateProps) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const problem = error instanceof ApiError ? error.problem : undefined;
  const reference = problem?.reference;
  return (
    <section className="dl-state" role="alert" aria-labelledby="dl-error-title">
      <Icon name="error" />
      <h1 id="dl-error-title" className="dl-state__title">
        {problem?.title ?? t("states.error.title")}
      </h1>
      <p className="dl-state__message">{problem?.detail ?? t("states.error.unknown")}</p>
      {reference !== undefined && (
        <p className="dl-state__reference">
          <span>{t("states.error.reference", { reference })}</span>
          <Button
            variant="ghost"
            icon="copy"
            onClick={() => {
              void navigator.clipboard.writeText(reference).then(() => {
                setCopied(true);
              });
            }}
          >
            {t(copied ? "states.error.copied" : "states.error.copy")}
          </Button>
        </p>
      )}
      {onRetry !== undefined && (
        <Button icon="refresh" onClick={onRetry}>
          {t("states.error.retry")}
        </Button>
      )}
    </section>
  );
}
