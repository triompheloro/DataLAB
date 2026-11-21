// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Popover.css";

import { type ReactNode, type RefObject, useEffect, useRef } from "react";
import { createPortal } from "react-dom";

import { useFloating } from "./floating.js";
import { tabbable } from "./focus.js";

export interface PopoverProps {
  /** The popover's accessible name. */
  label: string;
  /** The element it opens from, which gets focus back when it closes. */
  anchor: RefObject<HTMLElement | null>;
  children: ReactNode;
  /** Escape or a click elsewhere; `restore` asks to focus the anchor. */
  onClose: (restore: boolean) => void;
}

/** Content shown next to an element, mounted while open; not modal: a click elsewhere closes it;
 * Escape, or Tab past its ends, closes it and focus goes back to the anchor. */
export function Popover({ label, anchor, children, onClose }: PopoverProps) {
  const floating = useRef<HTMLDivElement>(null);
  const style = useFloating(anchor, floating, true);
  useEffect(() => {
    const root = floating.current;
    if (root !== null) {
      (tabbable(root)[0] ?? root).focus();
    }
  }, []);
  useEffect(() => {
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!floating.current?.contains(target) && !anchor.current?.contains(target)) {
        onClose(false);
      }
    };
    // Listened to before the page's own handlers, so that a dialog around the popover does not
    // also take the key.
    const keys = (event: KeyboardEvent) => {
      const root = floating.current;
      if (root === null || !root.contains(document.activeElement)) {
        return;
      }
      if (event.key === "Escape") {
        // An open list inside (a select, a completion) or a tooltip closes first, on its own.
        const expanded = document.activeElement?.getAttribute("aria-expanded") === "true";
        if (!event.defaultPrevented && !expanded) {
          event.preventDefault();
          onClose(true);
        }
        return;
      }
      if (event.key !== "Tab") {
        return;
      }
      // Tab past either end leaves the popover the way it came: back to the anchor, or on to
      // what follows the anchor.
      const inside = tabbable(root);
      const at = inside.findIndex((element) => element === document.activeElement);
      if (event.shiftKey && at <= 0) {
        event.preventDefault();
        onClose(true);
      } else if (!event.shiftKey && at === inside.length - 1) {
        onClose(true);
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", keys, true);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", keys, true);
    };
  }, [anchor, onClose]);
  return createPortal(
    <div
      ref={floating}
      role="dialog"
      aria-label={label}
      tabIndex={-1}
      className="dl-popover"
      style={style}
    >
      {children}
    </div>,
    document.body,
  );
}
