// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Popover.css";

import { type ReactNode, type RefObject, useEffect, useRef } from "react";
import { createPortal } from "react-dom";

import { useFloating } from "./floating.js";
import { focusable } from "./focus.js";

export interface PopoverProps {
  /** The popover's accessible name. */
  label: string;
  /** The element it opens from, which gets focus back when it closes. */
  anchor: RefObject<HTMLElement | null>;
  children: ReactNode;
  /** Escape or a click elsewhere; `restore` asks to focus the anchor. */
  onClose: (restore: boolean) => void;
}

/** Content shown next to an element, mounted while open; not modal: a click elsewhere closes it,
 * Escape inside it closes it and focus goes back to the anchor. */
export function Popover({ label, anchor, children, onClose }: PopoverProps) {
  const floating = useRef<HTMLDivElement>(null);
  const style = useFloating(anchor, floating, true);
  useEffect(() => {
    const root = floating.current;
    if (root !== null) {
      (focusable(root)[0] ?? root).focus();
    }
  }, []);
  useEffect(() => {
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!floating.current?.contains(target) && !anchor.current?.contains(target)) {
        onClose(false);
      }
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && floating.current?.contains(document.activeElement) === true) {
        event.preventDefault();
        onClose(true);
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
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
