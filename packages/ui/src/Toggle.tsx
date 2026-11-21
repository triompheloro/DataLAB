// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Choice.css";

import { useId } from "react";

import { classes } from "./classes.js";

export interface ToggleProps {
  label: string;
  /** Only for a setting that applies at once (design-system.md, "Checkbox, radio, toggle"). */
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  readOnly?: boolean;
}

/** An on and off switch for a setting that applies immediately. */
export function Toggle({
  label,
  checked,
  onChange,
  disabled = false,
  readOnly = false,
}: ToggleProps) {
  const id = useId();
  return (
    <div className={classes("dl-choice", disabled && "dl-choice--disabled")}>
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        aria-readonly={readOnly || undefined}
        className={classes("dl-toggle", readOnly && "dl-toggle--read-only")}
        disabled={disabled}
        onClick={() => {
          if (!readOnly) {
            onChange(!checked);
          }
        }}
      >
        <span className="dl-toggle__thumb" />
      </button>
      <label htmlFor={id}>{label}</label>
    </div>
  );
}
