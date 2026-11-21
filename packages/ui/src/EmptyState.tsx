// SPDX-License-Identifier: AGPL-3.0-or-later
import "./EmptyState.css";

import { Button } from "./Button.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";

export interface EmptyStateProps {
  /** One sentence saying what belongs here. */
  message: string;
  /** The one primary action that fills it. */
  action?: { label: string; onClick: () => void; icon?: IconName };
  icon?: IconName;
}

/** What an empty place holds, and the action that fills it (design-system.md, "Empty state"). */
export function EmptyState({ message, action, icon }: EmptyStateProps) {
  return (
    <div className="dl-empty">
      {icon !== undefined && (
        <span className="dl-empty__icon">
          <Icon name={icon} />
        </span>
      )}
      <p className="dl-empty__message">{message}</p>
      {action !== undefined && (
        <Button variant="primary" icon={action.icon} onClick={action.onClick}>
          {action.label}
        </Button>
      )}
    </div>
  );
}
