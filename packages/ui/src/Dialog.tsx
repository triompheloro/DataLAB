// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Dialog.css";

import { type ReactNode, useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";

import { focusable } from "./focus.js";

export interface DialogProps {
  title: string;
  children: ReactNode;
  /** The buttons, at the bottom right; the primary one last (design-system.md, "Dialog"). */
  actions: ReactNode;
  /** Escape, or the caller's own cancel button. */
  onClose: () => void;
}

/** A modal dialog, mounted while open: focus stays inside, Escape closes, and focus goes back to
 * where it was when the dialog closes. */
export function Dialog({ title, children, actions, onClose }: DialogProps) {
  const id = useId();
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const root = panel.current;
    if (root !== null) {
      (focusable(root)[0] ?? root).focus();
    }
    return () => {
      before?.focus();
    };
  }, []);
  // A modal dialog owns the keyboard while it is open.
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
      const root = panel.current;
      if (event.key !== "Tab" || root === null) {
        return;
      }
      const inside = focusable(root);
      const first = inside[0];
      const last = inside.at(-1);
      if (first === undefined || last === undefined) {
        event.preventDefault();
        return;
      }
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", keys);
    return () => {
      document.removeEventListener("keydown", keys);
    };
  }, [onClose]);
  return createPortal(
    <div className="dl-dialog__backdrop">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        tabIndex={-1}
        className="dl-dialog"
      >
        <h2 id={`${id}-title`} className="dl-dialog__title">
          {title}
        </h2>
        <div className="dl-dialog__body">{children}</div>
        <div className="dl-dialog__actions">{actions}</div>
      </div>
    </div>,
    document.body,
  );
}
