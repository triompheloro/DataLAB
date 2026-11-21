// SPDX-License-Identifier: AGPL-3.0-or-later
import "./SplitButton.css";

import { type KeyboardEvent, useCallback, useId, useRef, useState } from "react";

import { Button, type ButtonVariant } from "./Button.js";
import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";
import { Menu, type MenuEntry } from "./Menu.js";

export interface SplitButtonProps {
  /** The main action's label. */
  label: string;
  icon?: IconName;
  variant?: Exclude<ButtonVariant, "danger">;
  onClick: () => void;
  /** The name of the menu of related actions, for example "More ways to publish". */
  menuLabel: string;
  items: readonly MenuEntry[];
  onSelect: (id: string) => void;
  disabled?: boolean;
}

/** A main action and, beside it, a menu of related actions. */
export function SplitButton({
  label,
  icon,
  variant = "secondary",
  onClick,
  menuLabel,
  items,
  onSelect,
  disabled,
}: SplitButtonProps) {
  const [open, setOpen] = useState<false | "first" | "last">(false);
  const anchor = useRef<HTMLButtonElement>(null);
  const id = useId();
  const close = useCallback((restore: boolean) => {
    setOpen(false);
    if (restore) {
      anchor.current?.focus();
    }
  }, []);
  const keys = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(event.key === "ArrowDown" ? "first" : "last");
    }
  };
  return (
    <div role="group" aria-label={label} className="dl-split-button">
      <Button variant={variant} icon={icon} onClick={onClick} disabled={disabled}>
        {label}
      </Button>
      <button
        ref={anchor}
        type="button"
        aria-label={menuLabel}
        aria-haspopup="menu"
        aria-expanded={open !== false}
        aria-controls={open !== false ? id : undefined}
        className={classes("dl-button", `dl-button--${variant}`, "dl-button--icon-only")}
        disabled={disabled}
        onClick={() => {
          setOpen(open === false ? "first" : false);
        }}
        onKeyDown={keys}
      >
        <Icon name="menu" />
      </button>
      {open !== false && (
        <Menu
          id={id}
          label={menuLabel}
          items={items}
          anchor={anchor}
          initial={open}
          onSelect={onSelect}
          onClose={close}
        />
      )}
    </div>
  );
}
