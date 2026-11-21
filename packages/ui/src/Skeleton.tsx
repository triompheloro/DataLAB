// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Skeleton.css";

import { classes } from "./classes.js";

export interface SkeletonProps {
  /** Lines of text, a block (a chart, a card) or a circle (an avatar). */
  shape?: "text" | "block" | "circle";
  /** For text: how many lines. */
  lines?: number;
  /** What is loading, announced once; the shapes themselves are not read. */
  label: string;
}

/** A placeholder shaped like the content while it loads (design-system.md, "Skeleton"). */
export function Skeleton({ shape = "text", lines = 3, label }: SkeletonProps) {
  const count = shape === "text" ? Math.max(1, lines) : 1;
  return (
    <div
      role="status"
      aria-label={label}
      className={classes("dl-skeleton", `dl-skeleton--${shape}`)}
    >
      {Array.from({ length: count }, (_, index) => (
        <span key={index} aria-hidden="true" className="dl-skeleton__shape" />
      ))}
    </div>
  );
}
