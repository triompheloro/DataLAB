// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Input.css";

import { type InputHTMLAttributes, type ReactNode, type Ref, useId } from "react";

import { classes } from "./classes.js";
import { describedBy, Field } from "./Field.js";

export interface InputProps extends Omit<
  InputHTMLAttributes<HTMLInputElement>,
  "className" | "style" | "type" | "prefix" | "onChange" | "value"
> {
  label: string;
  type?: "text" | "number" | "password" | "search";
  value: string;
  onChange: (value: string) => void;
  description?: string;
  /** The validation message: the input is invalid while there is one. */
  message?: string;
  /** Shown before the value, for example a currency sign or an icon. */
  prefix?: ReactNode;
  /** Shown after the value, for example a unit. */
  suffix?: ReactNode;
  ref?: Ref<HTMLInputElement>;
}

/** A text, number, password or search input with its label and its validation message. */
export function Input({
  label,
  type = "text",
  value,
  onChange,
  description,
  message,
  prefix,
  suffix,
  disabled,
  readOnly,
  id: given,
  ...rest
}: InputProps) {
  const own = useId();
  const id = given ?? own;
  return (
    <Field id={id} label={label} description={description} message={message}>
      <div
        className={classes(
          "dl-control",
          message !== undefined && "dl-control--invalid",
          readOnly === true && "dl-control--read-only",
          disabled === true && "dl-control--disabled",
        )}
      >
        {prefix !== undefined && <span className="dl-control__affix">{prefix}</span>}
        <input
          {...rest}
          id={id}
          type={type}
          className="dl-input"
          value={value}
          disabled={disabled}
          readOnly={readOnly}
          aria-invalid={message !== undefined || undefined}
          aria-describedby={describedBy(id, description, message)}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        />
        {suffix !== undefined && <span className="dl-control__affix">{suffix}</span>}
      </div>
    </Field>
  );
}
