// SPDX-License-Identifier: AGPL-3.0-or-later
// The notification entry of the top bar. Notifications arrive with the server events of later
// work packages (FR-COLLAB-009); until then the list is empty and says so.
import { EmptyState, IconButton, Popover } from "@datalab/ui";
import { useRef, useState } from "react";

import { useI18n } from "../i18n/context.js";

export function NotificationEntry() {
  const { t } = useI18n();
  const anchor = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <>
      <IconButton
        ref={anchor}
        variant="ghost"
        icon="notifications"
        label={t("shell.notifications.label")}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => {
          setOpen((now) => !now);
        }}
      />
      {open && (
        <Popover
          label={t("shell.notifications.label")}
          anchor={anchor}
          onClose={(restore) => {
            setOpen(false);
            if (restore) {
              anchor.current?.focus();
            }
          }}
        >
          <EmptyState icon="notifications" message={t("shell.notifications.empty")} />
        </Popover>
      )}
    </>
  );
}
