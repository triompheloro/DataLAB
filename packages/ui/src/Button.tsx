// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Button.css";

import type { ButtonHTMLAttributes, ReactNode, Ref } from "react";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";
import { Spinner } from "./Spinner.js";
import { Tooltip } from "./Tooltip.js";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";

interface Common extends Omit<
  ButtonHTMLAttributes<HTMLButtonElement>,
  "className" | "style" | "children"
> {
  /** `primary` at most once per view (design-system.md, "Components"). */
  variant?: ButtonVariant;
  /** Busy: the button keeps its width, shows a spinner and cannot be pressed. */
  loading?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

export interface ButtonProps extends Common {
  /** The visible label: a verb (design-system.md, "Writing"). */
  children: ReactNode;
  icon?: IconName;
}

export interface IconButtonProps extends Common {
  icon: IconName;
  /** The accessible name, also shown as a tooltip. */
  label: string;
}

function content(icon: IconName | undefined, label: ReactNode, loading: boolean) {
  return (
    <>
      <span className="dl-button__content">
        {icon !== undefined && <Icon name={icon} />}
        {label}
      </span>
      {loading && (
        <span className="dl-button__busy">
          <Spinner />
        </span>
      )}
    </>
  );
}

/** A button with a visible label. */
export function Button({
  variant = "secondary",
  loading = false,
  icon,
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      {...rest}
      type={type}
      className={classes("dl-button", `dl-button--${variant}`, loading && "dl-button--loading")}
      disabled={disabled === true || loading}
      aria-busy={loading || undefined}
    >
      {content(icon, <span>{children}</span>, loading)}
    </button>
  );
}

/** A button showing only an icon: its name is required and shown as a tooltip. */
export function IconButton({
  variant = "ghost",
  loading = false,
  icon,
  label,
  disabled,
  type = "button",
  ...rest
}: IconButtonProps) {
  return (
    <Tooltip label={label} describes={false}>
      <button
        {...rest}
        type={type}
        aria-label={label}
        className={classes(
          "dl-button",
          `dl-button--${variant}`,
          "dl-button--icon-only",
          loading && "dl-button--loading",
        )}
        disabled={disabled === true || loading}
        aria-busy={loading || undefined}
      >
        {content(icon, null, loading)}
      </button>
    </Tooltip>
  );
}
