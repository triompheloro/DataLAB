// SPDX-License-Identifier: AGPL-3.0-or-later
import { Progress, Skeleton } from "@datalab/ui";

import { useI18n } from "../../i18n/context.js";
import { useProgressStage } from "./useProgressStage.js";

export interface LoadingStateProps {
  /** Given when the wait can be stopped: offered after 10 s (NFR-USE-007). */
  onCancel?: () => void;
}

/** A screen waiting for its data: nothing at first, then a skeleton, then progress in words. */
export function LoadingState({ onCancel }: LoadingStateProps) {
  const { t } = useI18n();
  const stage = useProgressStage();
  if (stage === "none") {
    return null;
  }
  if (stage === "placeholder") {
    return <Skeleton shape="text" lines={3} label={t("states.loading")} />;
  }
  const cancellable = stage === "cancellable" && onCancel !== undefined;
  return (
    <Progress
      label={t("states.loading")}
      text={t(stage === "cancellable" ? "states.stillLoading" : "states.loading")}
      {...(cancellable ? { onCancel, cancelLabel: t("states.cancel") } : {})}
    />
  );
}
