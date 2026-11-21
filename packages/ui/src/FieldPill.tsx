// SPDX-License-Identifier: AGPL-3.0-or-later
import "./FieldPill.css";

import { useEffect, useRef } from "react";

import { IconButton } from "./Button.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";
import type { MenuEntry } from "./Menu.js";
import { MenuButtonIcon } from "./MenuButtonIcon.js";

export interface FieldPillProps {
  /** The column or the measure. */
  name: string;
  /** Its type icon. */
  icon: IconName;
  /** The aggregation, for example "Sum", and its menu of other aggregations. */
  aggregation?: string;
  aggregationLabel?: string;
  aggregations?: readonly MenuEntry[];
  onAggregation?: (id: string) => void;
  /** The name of the remove button, for example "Remove Amount". */
  removeLabel: string;
  onRemove: () => void;
  /** Given, the pill can be dragged to another role. */
  onDragStart?: () => void;
}

/** A column or a measure placed in a role of a visual or a pivot (design-system.md, "Field pill"). */
export function FieldPill({
  name,
  icon,
  aggregation,
  aggregationLabel,
  aggregations,
  onAggregation,
  removeLabel,
  onRemove,
  onDragStart,
}: FieldPillProps) {
  // The pill is a group, not a control: its drag start is listened to natively. Its keyboard
  // alternative is the caller's menu (design-system.md, "Drag and drop").
  const pill = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const element = pill.current;
    if (element === null || onDragStart === undefined) {
      return undefined;
    }
    element.addEventListener("dragstart", onDragStart);
    return () => {
      element.removeEventListener("dragstart", onDragStart);
    };
  }, [onDragStart]);
  return (
    <span
      role="group"
      aria-label={name}
      ref={pill}
      className="dl-pill"
      draggable={onDragStart !== undefined}
    >
      <Icon name={icon} />
      <span className="dl-pill__name">{name}</span>
      {aggregation !== undefined && <span className="dl-pill__aggregation">{aggregation}</span>}
      {aggregations !== undefined &&
        onAggregation !== undefined &&
        aggregationLabel !== undefined && (
          <MenuButtonIcon
            label={aggregationLabel}
            icon="menu"
            items={aggregations}
            onSelect={onAggregation}
          />
        )}
      <IconButton icon="close" label={removeLabel} onClick={onRemove} />
    </span>
  );
}
