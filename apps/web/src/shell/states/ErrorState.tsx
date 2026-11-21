// SPDX-License-Identifier: AGPL-3.0-or-later
// An error in words: what happened, what to do, and the reference to quote (NFR-REL-007;
// README.md, "Rules that apply to every screen", 1; #85, decisions 8 and 9). A screen that
// failed shows it as its page; a refused action shows it inline, where the action is.
import { Button, Icon } from "@datalab/ui";
import { useId, useState } from "react";

import { ApiError } from "../../data/problem.js";
import { useI18n } from "../../i18n/context.js";

export interface ErrorStateProps {
  error: unknown;
  onRetry?: () => void;
  /** Inside a dialog or beside a control, under the screen's own heading. */
  inline?: boolean;
  /** What failed, when the answer gave no title. */
  fallbackTitle?: string;
}

export function ErrorState({ error, onRetry, inline = false, fallbackTitle }: ErrorStateProps) {
  const { t } = useI18n();
  const id = useId();
  const [copied, setCopied] = useState(false);
  const problem = error instanceof ApiError ? error.problem : undefined;
  const reference = problem?.reference;
  const title = problem?.title ?? fallbackTitle ?? t("states.error.title");
  return (
    <section
      className={inline ? "dl-state dl-state--inline" : "dl-state"}
      role="alert"
      aria-labelledby={id}
    >
      <Icon name="error" />
      {inline ? (
        <p id={id} className="dl-state__title dl-state__title--inline">
          {title}
        </p>
      ) : (
        <h1 id={id} className="dl-state__title">
          {title}
        </h1>
      )}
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
