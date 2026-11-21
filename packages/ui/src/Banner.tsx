// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Banner.css";

import type { ReactNode } from "react";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";

export interface BannerProps {
  kind: "info" | "warning" | "danger";
  /** The state of the page, for example "You are offline: changes are kept on this device." */
  children: ReactNode;
  /** A button or link that resolves the state. */
  action?: ReactNode;
}

const ICONS = new Map<BannerProps["kind"], IconName>([
  ["info", "info"],
  ["warning", "warning"],
  ["danger", "error"],
]);

/** A persistent state of the page (offline, read-only, unpublished changes), announced when it
 * appears. */
export function Banner({ kind, children, action }: BannerProps) {
  return (
    <div role="status" className={classes("dl-banner", `dl-banner--${kind}`)}>
      <Icon name={ICONS.get(kind) ?? "info"} />
      <div className="dl-banner__text">{children}</div>
      {action !== undefined && <div className="dl-banner__action">{action}</div>}
    </div>
  );
}
