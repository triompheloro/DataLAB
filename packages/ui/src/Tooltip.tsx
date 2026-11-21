// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Tooltip.css";

import {
  cloneElement,
  type FocusEvent,
  type MouseEvent,
  type ReactElement,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";

import { useFloating } from "./floating.js";

interface TriggerProps {
  "aria-describedby"?: string;
  onMouseEnter?: (event: MouseEvent<HTMLElement>) => void;
  onMouseLeave?: (event: MouseEvent<HTMLElement>) => void;
  onFocus?: (event: FocusEvent<HTMLElement>) => void;
  onBlur?: (event: FocusEvent<HTMLElement>) => void;
}

export interface TooltipProps {
  /** A label, never information the user needs that is not elsewhere (design-system.md). */
  label: string;
  /** The element described: it must be focusable. */
  children: ReactElement<TriggerProps>;
  /** Whether the label also describes the element; off when it is already its name. */
  describes?: boolean;
}

/** How long a tooltip stays after the pointer leaves, to let it reach the tooltip. */
export const TOOLTIP_LEAVE_MS = 100;

/** A label shown on hover and on keyboard focus; it can be hovered; Escape hides it. */
export function Tooltip({ label, children, describes = true }: TooltipProps) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const anchor = useRef<HTMLSpanElement>(null);
  const floating = useRef<HTMLDivElement>(null);
  const style = useFloating(anchor, floating, open);
  const leaving = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const stay = () => {
    clearTimeout(leaving.current);
  };
  // Leaving the trigger, the pointer may cross to the tooltip: it closes only once the pointer is
  // on neither (WCAG 1.4.13).
  const leave = () => {
    stay();
    leaving.current = setTimeout(() => {
      setOpen(false);
    }, TOOLTIP_LEAVE_MS);
  };
  useEffect(() => stay, []);
  // The tooltip is not a control: its pointer is followed natively, not by a React handler.
  useEffect(() => {
    const element = floating.current;
    if (!open || element === null) {
      return undefined;
    }
    element.addEventListener("mouseenter", stay);
    element.addEventListener("mouseleave", leave);
    return () => {
      element.removeEventListener("mouseenter", stay);
      element.removeEventListener("mouseleave", leave);
    };
  });
  useEffect(() => {
    if (!open) {
      return undefined;
    }
    // Before the page's own handlers: Escape hides the tooltip and nothing else.
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
      }
    };
    document.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("keydown", escape, true);
    };
  }, [open]);
  const own = children.props;
  const trigger = cloneElement(children, {
    "aria-describedby": describes ? id : own["aria-describedby"],
    onMouseEnter: (event: MouseEvent<HTMLElement>) => {
      stay();
      setOpen(true);
      own.onMouseEnter?.(event);
    },
    onMouseLeave: (event: MouseEvent<HTMLElement>) => {
      leave();
      own.onMouseLeave?.(event);
    },
    onFocus: (event: FocusEvent<HTMLElement>) => {
      setOpen(true);
      own.onFocus?.(event);
    },
    onBlur: (event: FocusEvent<HTMLElement>) => {
      setOpen(false);
      own.onBlur?.(event);
    },
  });
  return (
    <span ref={anchor} className="dl-tooltip-anchor">
      {trigger}
      {describes && !open && (
        <span id={id} className="dl-visually-hidden">
          {label}
        </span>
      )}
      {open &&
        createPortal(
          <div
            ref={floating}
            id={describes ? id : undefined}
            role="tooltip"
            className="dl-tooltip"
            style={style}
          >
            {label}
          </div>,
          document.body,
        )}
    </span>
  );
}
