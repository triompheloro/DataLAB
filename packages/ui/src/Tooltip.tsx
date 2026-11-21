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

/** A label shown on hover and on keyboard focus; Escape hides it. */
export function Tooltip({ label, children, describes = true }: TooltipProps) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const anchor = useRef<HTMLSpanElement>(null);
  const floating = useRef<HTMLDivElement>(null);
  const style = useFloating(anchor, floating, open);
  useEffect(() => {
    if (!open) {
      return undefined;
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
      }
    };
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("keydown", escape);
    };
  }, [open]);
  const own = children.props;
  const trigger = cloneElement(children, {
    "aria-describedby": describes ? id : own["aria-describedby"],
    onMouseEnter: (event: MouseEvent<HTMLElement>) => {
      setOpen(true);
      own.onMouseEnter?.(event);
    },
    onMouseLeave: (event: MouseEvent<HTMLElement>) => {
      setOpen(false);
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
