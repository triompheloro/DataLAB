// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Button.css";

import { type KeyboardEvent, useCallback, useId, useRef, useState } from "react";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";
import { Menu, type MenuEntry } from "./Menu.js";
import { Tooltip } from "./Tooltip.js";

export interface MenuButtonIconProps {
  /** The button's name, also its tooltip, for example "Step actions". */
  label: string;
  icon?: IconName;
  items: readonly MenuEntry[];
  onSelect: (id: string) => void;
  disabled?: boolean;
}

/** The `⋯` button: an icon-only button that opens a menu of actions. */
export function MenuButtonIcon({
  label,
  icon = "more",
  items,
  onSelect,
  disabled,
}: MenuButtonIconProps) {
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
      <Tooltip label={label} describes={false}>
        <button
          ref={anchor}
          type="button"
          aria-label={label}
          aria-haspopup="menu"
          aria-expanded={open !== false}
          aria-controls={open !== false ? id : undefined}
          className={classes("dl-button", "dl-button--ghost", "dl-button--icon-only")}
          disabled={disabled}
          onClick={() => {
            setOpen(open === false ? "first" : false);
          }}
          onKeyDown={keys}
        >
          <span className="dl-button__content">
            <Icon name={icon} />
          </span>
        </button>
      </Tooltip>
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
