// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Icon.css";

import { type IconName, ICONS } from "./icons.js";

const BY_NAME = new Map(Object.entries(ICONS) as [IconName, (typeof ICONS)[IconName]][]);

export interface IconProps {
  /** The icon's meaning, from the action-to-icon table (design-system.md, "Icons"). */
  name: IconName;
  /** A label for an icon that carries meaning alone; without one, the icon is decorative. */
  label?: string;
}

/** An icon of the design system's set, sized to the text around it. */
export function Icon({ name, label }: IconProps) {
  const Svg = BY_NAME.get(name) ?? ICONS.help;
  return label === undefined ? (
    <Svg className="dl-icon" aria-hidden="true" focusable="false" />
  ) : (
    <Svg className="dl-icon" role="img" aria-label={label} focusable="false" />
  );
}
