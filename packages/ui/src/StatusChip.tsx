// SPDX-License-Identifier: AGPL-3.0-or-later
import "./StatusChip.css";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";

export type Status =
  "draft" | "published" | "running" | "queued" | "succeeded" | "failed" | "stale" | "stopped";

/** The colour of each status; the word and the icon carry the meaning as well. */
const TONES = new Map<Status, "neutral" | "info" | "success" | "warning" | "danger">([
  ["draft", "neutral"],
  ["published", "success"],
  ["running", "info"],
  ["queued", "neutral"],
  ["succeeded", "success"],
  ["failed", "danger"],
  ["stale", "warning"],
  ["stopped", "neutral"],
]);

export interface StatusChipProps {
  status: Status;
  /** The status word in the user's language: `Draft`, `Published`, … */
  label: string;
}

/** A status shown with an icon, a word and a colour (design-system.md, "Badge / status chip"). */
export function StatusChip({ status, label }: StatusChipProps) {
  const icon: IconName = `status-${status}`;
  return (
    <span className={classes("dl-chip", `dl-chip--${TONES.get(status) ?? "neutral"}`)}>
      <Icon name={icon} />
      {label}
    </span>
  );
}

export interface BadgeProps {
  /** A count or a short word. */
  children: string | number;
  /** What the badge counts, for assistive technology, when the number alone says too little. */
  label?: string;
}

/** A small neutral count or word, for example the number of comments. */
export function Badge({ children, label }: BadgeProps) {
  return label === undefined ? (
    <span className="dl-chip dl-chip--neutral dl-chip--badge">{children}</span>
  ) : (
    <span className="dl-chip dl-chip--neutral dl-chip--badge">
      <span aria-hidden="true">{children}</span>
      <span className="dl-visually-hidden">{label}</span>
    </span>
  );
}
