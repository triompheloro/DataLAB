// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Choice.css";
import "./Field.css";

import { useId } from "react";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";

export interface RadioOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface RadioGroupProps {
  /** The question the options answer. */
  label: string;
  options: readonly RadioOption[];
  value: string | null;
  onChange: (value: string) => void;
  disabled?: boolean;
  readOnly?: boolean;
  /** The validation message: the group is invalid while there is one. */
  message?: string;
}

/** One choice among a few options, all visible; arrows move between them. */
export function RadioGroup({
  label,
  options,
  value,
  onChange,
  disabled = false,
  readOnly = false,
  message,
}: RadioGroupProps) {
  const name = useId();
  return (
    <div
      role="radiogroup"
      className="dl-radio-group"
      aria-labelledby={`${name}-label`}
      aria-disabled={disabled || undefined}
      aria-readonly={readOnly || undefined}
      aria-invalid={message !== undefined || undefined}
      aria-describedby={message !== undefined ? `${name}-message` : undefined}
    >
      <span id={`${name}-label`} className="dl-field__label">
        {label}
      </span>
      {options.map((option) => (
        <label
          key={option.value}
          className={classes(
            "dl-choice",
            (disabled || option.disabled === true) && "dl-choice--disabled",
            readOnly && "dl-choice--read-only",
            message !== undefined && "dl-choice--invalid",
          )}
        >
          <input
            type="radio"
            name={name}
            className="dl-choice__input"
            value={option.value}
            checked={value === option.value}
            disabled={disabled || option.disabled === true}
            onChange={() => {
              if (!readOnly) {
                onChange(option.value);
              }
            }}
          />
          <span className="dl-choice__box dl-choice__box--round" aria-hidden="true" />
          <span>{option.label}</span>
        </label>
      ))}
      {message !== undefined && (
        <p id={`${name}-message`} className="dl-field__message">
          <Icon name="error" />
          {message}
        </p>
      )}
    </div>
  );
}
