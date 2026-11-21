// SPDX-License-Identifier: AGPL-3.0-or-later
import "./SegmentedControl.css";

import { useId } from "react";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";

export interface Segment {
  value: string;
  label: string;
  icon?: IconName;
  disabled?: boolean;
  /** Why the segment is disabled, read with it and shown on hover. */
  reason?: string;
}

export interface SegmentedControlProps {
  label: string;
  /** From 2 to 4 exclusive options (design-system.md, "Segmented control"). */
  options: readonly Segment[];
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}

/** 2 to 4 exclusive options side by side; arrows move between them. */
export function SegmentedControl({
  label,
  options,
  value,
  onChange,
  disabled = false,
}: SegmentedControlProps) {
  const name = useId();
  if (options.length < 2 || options.length > 4) {
    throw new RangeError("a segmented control has 2 to 4 options");
  }
  return (
    <fieldset className="dl-segmented" disabled={disabled}>
      <legend className="dl-visually-hidden">{label}</legend>
      {options.map((option, index) => {
        const reason = option.disabled === true ? option.reason : undefined;
        return (
          <span key={option.value} className="dl-segmented__slot">
            <label
              title={reason}
              className={classes(
                "dl-segmented__option",
                (disabled || option.disabled === true) && "dl-segmented__option--disabled",
              )}
            >
              <input
                type="radio"
                name={name}
                value={option.value}
                className="dl-segmented__input"
                checked={value === option.value}
                disabled={option.disabled}
                aria-describedby={
                  reason !== undefined ? `${name}-reason-${String(index)}` : undefined
                }
                onChange={() => {
                  onChange(option.value);
                }}
              />
              <span className="dl-segmented__face">
                {option.icon !== undefined && <Icon name={option.icon} />}
                {option.label}
              </span>
            </label>
            {reason !== undefined && (
              <span id={`${name}-reason-${String(index)}`} className="dl-visually-hidden">
                {reason}
              </span>
            )}
          </span>
        );
      })}
    </fieldset>
  );
}
