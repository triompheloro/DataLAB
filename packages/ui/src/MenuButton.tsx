// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Button.css";

import { type KeyboardEvent, useCallback, useId, useRef, useState } from "react";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";
import { Menu, type MenuEntry } from "./Menu.js";

export interface MenuButtonProps {
  /** The visible label, for example "New". */
  label: string;
  icon?: IconName;
  variant?: "primary" | "secondary" | "ghost";
  items: readonly MenuEntry[];
  onSelect: (id: string) => void;
  disabled?: boolean;
}

/** A button that opens a menu of actions (`New ▾`). */
export function MenuButton({
  label,
  icon,
  variant = "secondary",
  items,
  onSelect,
  disabled,
}: MenuButtonProps) {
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
    <>
      <button
        ref={anchor}
        type="button"
        className={classes("dl-button", `dl-button--${variant}`)}
        aria-haspopup="menu"
        aria-expanded={open !== false}
        aria-controls={open !== false ? id : undefined}
        disabled={disabled}
        onClick={() => {
          setOpen(open === false ? "first" : false);
        }}
        onKeyDown={keys}
      >
        <span className="dl-button__content">
          {icon !== undefined && <Icon name={icon} />}
          <span>{label}</span>
          <Icon name="menu" />
        </span>
      </button>
      {open !== false && (
        <Menu
          id={id}
          label={label}
          items={items}
          anchor={anchor}
          initial={open}
          onSelect={onSelect}
          onClose={close}
        />
      )}
    </>
  );
}
