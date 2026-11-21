// SPDX-License-Identifier: AGPL-3.0-or-later
// Placement of menus, list boxes, popovers and tooltips next to their anchor (#77, decision 6):
// below the anchor, or above it when there is no room below; kept inside the viewport.
import { type CSSProperties, type RefObject, useLayoutEffect, useState } from "react";

export type Side = "below" | "above";

const GAP = 4;

/** Where a floating element of `size` goes next to `anchor`, in viewport coordinates. */
export function placement(
  anchor: DOMRect,
  size: { width: number; height: number },
  viewport: { width: number; height: number },
): { top: number; left: number; side: Side } {
  const below = anchor.bottom + GAP + size.height <= viewport.height;
  const above = anchor.top - GAP - size.height >= 0;
  const side: Side = below || !above ? "below" : "above";
  const top = side === "below" ? anchor.bottom + GAP : anchor.top - GAP - size.height;
  const left = Math.max(0, Math.min(anchor.left, viewport.width - size.width));
  return { top, left, side };
}

/** The fixed position of `floating` next to `anchor` while `open`, updated on scroll and resize. */
export function useFloating(
  anchor: RefObject<HTMLElement | null>,
  floating: RefObject<HTMLElement | null>,
  open: boolean,
): CSSProperties {
  const [style, setStyle] = useState<CSSProperties>({ position: "fixed", top: 0, left: 0 });
  useLayoutEffect(() => {
    if (!open) {
      return undefined;
    }
    const update = () => {
      const target = anchor.current;
      const element = floating.current;
      if (target === null || element === null) {
        return;
      }
      const rect = target.getBoundingClientRect();
      const { top, left } = placement(
        rect,
        { width: element.offsetWidth, height: element.offsetHeight },
        { width: window.innerWidth, height: window.innerHeight },
      );
      setStyle({ position: "fixed", top, left, minWidth: rect.width });
    };
    update();
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [anchor, floating, open]);
  return style;
}
