// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Choice.css";
import "./Field.css";

import { useEffect, useId, useRef } from "react";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";

export interface CheckboxProps {
  label: string;
  checked: boolean;
  /** Some but not all of what it stands for is checked. */
  indeterminate?: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  readOnly?: boolean;
  /** The validation message: the checkbox is invalid while there is one. */
  message?: string;
}

/** A checkbox with its label. */
export function Checkbox({
  label,
  checked,
  indeterminate = false,
  onChange,
  disabled = false,
  readOnly = false,
  message,
}: CheckboxProps) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (input.current !== null) {
      input.current.indeterminate = indeterminate;
    }
  }, [indeterminate]);
  return (
    <div className="dl-choice-field">
      <label
        className={classes(
          "dl-choice",
          disabled && "dl-choice--disabled",
          readOnly && "dl-choice--read-only",
          message !== undefined && "dl-choice--invalid",
        )}
      >
        <input
          ref={input}
          type="checkbox"
          className="dl-choice__input"
          checked={checked}
          disabled={disabled}
          aria-readonly={readOnly || undefined}
          aria-invalid={message !== undefined || undefined}
          aria-describedby={message !== undefined ? `${id}-message` : undefined}
          onChange={(event) => {
            if (!readOnly) {
              onChange(event.target.checked);
            }
          }}
        />
        <span className="dl-choice__box" aria-hidden="true">
          {indeterminate ? <Icon name="indeterminate" /> : checked && <Icon name="check" />}
        </span>
        <span>{label}</span>
      </label>
      {message !== undefined && (
        <p id={`${id}-message`} className="dl-field__message">
          <Icon name="error" />
          {message}
        </p>
      )}
    </div>
  );
}
