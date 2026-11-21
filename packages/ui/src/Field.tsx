// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Field.css";

import type { ReactNode } from "react";

import { Icon } from "./Icon.js";

export interface FieldProps {
  id: string;
  label: string;
  /** Help under the label. */
  description?: string;
  /** What is wrong with the value: the control is invalid while there is one. */
  message?: string;
  children: ReactNode;
}

/** The ids of a field's description and message, for `aria-describedby`. */
export function describedBy(
  id: string,
  description?: string,
  message?: string,
): string | undefined {
  const ids = [
    description !== undefined && `${id}-description`,
    message !== undefined && `${id}-message`,
  ];
  const found = ids.filter((part): part is string => part !== false);
  return found.length > 0 ? found.join(" ") : undefined;
}

/** A label, its control, and the validation message below it (design-system.md, "Input"). */
export function Field({ id, label, description, message, children }: FieldProps) {
  return (
    <div className="dl-field">
      <label id={`${id}-label`} className="dl-field__label" htmlFor={id}>
        {label}
      </label>
      {description !== undefined && (
        <p id={`${id}-description`} className="dl-field__description">
          {description}
        </p>
      )}
      {children}
      {message !== undefined && (
        <p id={`${id}-message`} className="dl-field__message">
          <Icon name="error" />
          {message}
        </p>
      )}
    </div>
  );
}
