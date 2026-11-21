// SPDX-License-Identifier: AGPL-3.0-or-later
import "./StepItem.css";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";
import type { MenuEntry } from "./Menu.js";
import { MenuButtonIcon } from "./MenuButtonIcon.js";

export type StepState = "default" | "selected" | "disabled" | "failed" | "not-evaluated";

export interface StepItemProps {
  number: number;
  icon: IconName;
  name: string;
  /** One line saying what the step does. */
  summary: string;
  state?: StepState;
  /** The word for the state, read with the step and shown beside its icon. */
  stateLabel?: string;
  onSelect: () => void;
  /** The step's actions, the move actions included: the keyboard way to reorder steps. */
  menuLabel: string;
  actions: readonly MenuEntry[];
  onAction: (id: string) => void;
  /** Given, the step can be dragged to another place. */
  onDragStart?: () => void;
}

const STATE_ICONS = new Map<StepState, IconName>([
  ["failed", "status-failed"],
  ["not-evaluated", "status-queued"],
  ["disabled", "hide"],
]);

/** One step of a recipe or a pipeline: number, icon, name, summary, state and menu
 * (design-system.md, "Step item"). */
export function StepItem({
  number,
  icon,
  name,
  summary,
  state = "default",
  stateLabel,
  onSelect,
  menuLabel,
  actions,
  onAction,
  onDragStart,
}: StepItemProps) {
  const stateIcon = STATE_ICONS.get(state);
  return (
    <div role="group" aria-label={name} className={classes("dl-step", `dl-step--${state}`)}>
      {onDragStart !== undefined && (
        <span className="dl-step__drag" aria-hidden="true">
          <Icon name="drag" />
        </span>
      )}
      <button
        type="button"
        className="dl-step__main"
        aria-pressed={state === "selected"}
        draggable={onDragStart !== undefined}
        onDragStart={onDragStart}
        title={summary}
        onClick={onSelect}
      >
        <span className="dl-step__number">{number}</span>
        <Icon name={icon} />
        <span className="dl-step__text">
          <span className="dl-step__name">{name}</span>
          <span className="dl-step__summary">{summary}</span>
        </span>
        {stateIcon !== undefined && stateLabel !== undefined && (
          <span className="dl-step__state">
            <Icon name={stateIcon} />
            {stateLabel}
          </span>
        )}
      </button>
      <MenuButtonIcon label={menuLabel} items={actions} onSelect={onAction} />
    </div>
  );
}
