// SPDX-License-Identifier: AGPL-3.0-or-later
import "./SidePanel.css";

import { type PointerEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";

import { IconButton } from "./Button.js";
import { classes } from "./classes.js";

export interface SidePanelProps {
  /** The panel's heading. */
  title: string;
  side: "left" | "right";
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The names of the collapse and expand buttons and of the width control. */
  collapseLabel: string;
  expandLabel: string;
  resizeLabel: string;
  /** Where the width is remembered between visits, in this browser. */
  storageKey?: string;
  children: ReactNode;
}

// The width moves in steps of 16 px from the minimum; the maximum is on that grid.
export const PANEL_WIDTH = { min: 200, initial: 280, max: 552, step: 16 } as const;

function remembered(key: string | undefined): number {
  if (key === undefined) {
    return PANEL_WIDTH.initial;
  }
  try {
    const value = Number(window.localStorage.getItem(key));
    return value >= PANEL_WIDTH.min && value <= PANEL_WIDTH.max
      ? clamp(value)
      : PANEL_WIDTH.initial;
  } catch {
    return PANEL_WIDTH.initial;
  }
}

/** The nearest width on the grid of steps, within the bounds. */
function clamp(width: number): number {
  const steps = Math.round((width - PANEL_WIDTH.min) / PANEL_WIDTH.step);
  return Math.min(
    PANEL_WIDTH.max,
    Math.max(PANEL_WIDTH.min, PANEL_WIDTH.min + steps * PANEL_WIDTH.step),
  );
}

/** A collapsible panel at the side of an editor, resized by dragging its edge or with the arrows
 * of its width control; it remembers its width. */
export function SidePanel({
  title,
  side,
  open,
  onOpenChange,
  collapseLabel,
  expandLabel,
  resizeLabel,
  storageKey,
  children,
}: SidePanelProps) {
  const id = useId();
  const [width, setWidth] = useState(() => remembered(storageKey));
  const resize = (next: number) => {
    const value = clamp(next);
    setWidth(value);
    if (storageKey !== undefined) {
      try {
        window.localStorage.setItem(storageKey, String(value));
      } catch {
        // Storage refused (private browsing): the width is kept for this visit only.
      }
    }
  };
  // Dragging the edge towards the main area widens the panel.
  const direction = side === "left" ? 1 : -1;
  const drag = (event: PointerEvent<HTMLSpanElement>) => {
    const start = event.clientX;
    const from = width;
    const handle = event.currentTarget;
    handle.setPointerCapture(event.pointerId);
    const move = (moved: globalThis.PointerEvent) => {
      resize(from + direction * (moved.clientX - start));
    };
    const stop = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", stop);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", stop);
  };
  // The button pressed goes away with the state it changed: focus moves to the one that replaces
  // it, so that keyboard users do not lose their place.
  const toggle = useRef<HTMLButtonElement>(null);
  const handOver = useRef(false);
  const change = (next: boolean) => {
    handOver.current = true;
    onOpenChange(next);
  };
  useEffect(() => {
    if (handOver.current) {
      handOver.current = false;
      toggle.current?.focus();
    }
  }, [open]);
  const icon = side === "left" ? "side-bar" : "right-panel";
  if (!open) {
    return (
      <div
        className={classes("dl-side-panel", "dl-side-panel--collapsed", `dl-side-panel--${side}`)}
      >
        <IconButton
          icon={icon}
          label={expandLabel}
          aria-expanded={false}
          ref={toggle}
          onClick={() => {
            change(true);
          }}
        />
      </div>
    );
  }
  return (
    <section
      aria-labelledby={`${id}-title`}
      className={classes("dl-side-panel", `dl-side-panel--${side}`)}
      style={{ width }}
    >
      <header className="dl-side-panel__header">
        <h2 id={`${id}-title`} className="dl-side-panel__title">
          {title}
        </h2>
        <IconButton
          icon={icon}
          label={collapseLabel}
          aria-expanded={true}
          aria-controls={`${id}-content`}
          ref={toggle}
          onClick={() => {
            change(false);
          }}
        />
      </header>
      <div id={`${id}-content`} className="dl-side-panel__content">
        {children}
      </div>
      <label className="dl-side-panel__resize">
        <span className="dl-visually-hidden">{resizeLabel}</span>
        <input
          type="range"
          className="dl-side-panel__range"
          min={PANEL_WIDTH.min}
          max={PANEL_WIDTH.max}
          step={PANEL_WIDTH.step}
          value={width}
          onChange={(event) => {
            resize(Number(event.target.value));
          }}
        />
        <span aria-hidden="true" className="dl-side-panel__handle" onPointerDown={drag} />
      </label>
    </section>
  );
}
