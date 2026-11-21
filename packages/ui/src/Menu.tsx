// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Menu.css";

import { type KeyboardEvent, type RefObject, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { classes } from "./classes.js";
import { useFloating } from "./floating.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";

export interface MenuAction {
  id: string;
  label: string;
  icon?: IconName;
  disabled?: boolean;
  /** A destructive action, shown in the danger colour. */
  danger?: boolean;
  /** The keyboard shortcut, as shown to the user. */
  shortcut?: string;
}

export type MenuEntry = MenuAction | { separator: true; id: string };

export interface MenuProps {
  id?: string;
  /** The menu's accessible name. */
  label: string;
  items: readonly MenuEntry[];
  anchor: RefObject<HTMLElement | null>;
  /** Where focus starts when the menu opens. */
  initial?: "first" | "last";
  onSelect: (id: string) => void;
  /** Closed by Escape, Tab, a choice or a click elsewhere; `restore` asks to focus the anchor. */
  onClose: (restore: boolean) => void;
}

function isAction(entry: MenuEntry): entry is MenuAction {
  return !("separator" in entry);
}

/** A menu of actions (WAI-ARIA menu pattern), mounted while it is open: arrows, Home and End
 * move; Enter or Space chooses; Escape closes. */
export function Menu({
  id,
  label,
  items,
  anchor,
  initial = "first",
  onSelect,
  onClose,
}: MenuProps) {
  const floating = useRef<HTMLDivElement>(null);
  const style = useFloating(anchor, floating, true);
  const enabled = items.filter(isAction).filter((item) => item.disabled !== true);
  const [active, setActive] = useState(initial === "first" ? 0 : Math.max(0, enabled.length - 1));
  const focused = enabled.at(active)?.id;
  useEffect(() => {
    if (focused !== undefined) {
      floating.current?.querySelector<HTMLElement>(`[data-id="${CSS.escape(focused)}"]`)?.focus();
    }
  }, [focused]);
  useEffect(() => {
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!floating.current?.contains(target) && !anchor.current?.contains(target)) {
        onClose(false);
      }
    };
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
    };
  }, [anchor, onClose]);
  const choose = (item: MenuAction) => {
    if (item.disabled !== true) {
      onSelect(item.id);
      onClose(true);
    }
  };
  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    const count = enabled.length;
    const moves: Record<string, number> = {
      ArrowDown: (active + 1) % count,
      ArrowUp: (active - 1 + count) % count,
      Home: 0,
      End: count - 1,
    };
    const move = moves[event.key];
    if (move !== undefined) {
      event.preventDefault();
      setActive(move);
    } else if (event.key === "Escape") {
      event.preventDefault();
      onClose(true);
    } else if (event.key === "Tab") {
      // Focus goes back to the button first, so that Tab moves on from there.
      onClose(true);
    }
  };
  return createPortal(
    <div
      ref={floating}
      id={id}
      role="menu"
      tabIndex={-1}
      aria-label={label}
      className="dl-menu"
      style={style}
      onKeyDown={keys}
    >
      {items.map((entry) =>
        isAction(entry) ? (
          <div
            key={entry.id}
            data-id={entry.id}
            role="menuitem"
            tabIndex={-1}
            aria-disabled={entry.disabled === true || undefined}
            className={classes("dl-menu__item", entry.danger === true && "dl-menu__item--danger")}
            onClick={() => {
              choose(entry);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                choose(entry);
              }
            }}
          >
            {entry.icon !== undefined && <Icon name={entry.icon} />}
            <span className="dl-menu__label">{entry.label}</span>
            {entry.shortcut !== undefined && (
              <kbd className="dl-menu__shortcut">{entry.shortcut}</kbd>
            )}
          </div>
        ) : (
          <div key={entry.id} role="separator" className="dl-menu__separator" />
        ),
      )}
    </div>,
    document.body,
  );
}
