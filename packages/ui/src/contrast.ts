// SPDX-License-Identifier: AGPL-3.0-or-later
// Contrast of the colour tokens (design-system.md, "Colour tokens"; WCAG 2.2 AA; #77,
// decision 9). The pairs measured, the ratio each needs and the ratio each has, in both themes;
// the test requires every needed ratio and the gallery publishes them all.
import { type ColourToken, type Theme, TOKENS } from "./tokens.js";

/** Why a pair is measured: text needs 4.5:1; borders and focus indicators 3:1; the rest is shown. */
export type Need = "text" | "non-text" | "exempt";

export interface Pair {
  foreground: ColourToken;
  background: ColourToken;
  need: Need;
}

export interface Measure extends Pair {
  theme: Theme;
  ratio: number;
  required: number | null;
  passes: boolean;
}

const REQUIRED: Record<Need, number | null> = { text: 4.5, "non-text": 3, exempt: null };

const BACKGROUNDS: readonly ColourToken[] = [
  "bg-app",
  "bg-surface",
  "bg-raised",
  "bg-subtle",
  "bg-selected",
];
const TEXT: readonly ColourToken[] = [
  "text",
  "text-muted",
  "accent",
  "success",
  "warning",
  "danger",
  "info",
];
const NON_TEXT: readonly ColourToken[] = ["border-strong", "focus-ring"];
// Disabled controls (WCAG 1.4.3) and decorative separators are not required to contrast.
const EXEMPT: readonly ColourToken[] = ["text-disabled", "border"];

function across(foregrounds: readonly ColourToken[], need: Need): Pair[] {
  return foregrounds.flatMap((foreground) =>
    BACKGROUNDS.map((background) => ({ foreground, background, need })),
  );
}

export const PAIRS: readonly Pair[] = [
  ...across(TEXT, "text"),
  { foreground: "on-accent", background: "accent", need: "text" },
  { foreground: "on-accent", background: "accent-hover", need: "text" },
  ...across(NON_TEXT, "non-text"),
  ...across(EXEMPT, "exempt"),
];

function channel(value: number): number {
  const scaled = value / 255;
  return scaled <= 0.04045 ? scaled / 12.92 : ((scaled + 0.055) / 1.055) ** 2.4;
}

/** The relative luminance of a `#rrggbb` colour (WCAG 2.2, "relative luminance"). */
export function luminance(colour: string): number {
  const match = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(colour);
  if (match === null) {
    throw new Error(`not a #rrggbb colour: ${colour}`);
  }
  const [red, green, blue] = [match[1], match[2], match[3]].map((part) =>
    channel(Number.parseInt(part ?? "", 16)),
  ) as [number, number, number];
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

/** The contrast ratio of two colours, from 1 to 21. */
export function ratio(first: string, second: string): number {
  const [light, dark] = [luminance(first), luminance(second)].sort((a, b) => b - a) as [
    number,
    number,
  ];
  return (light + 0.05) / (dark + 0.05);
}

const COLOURS = new Map(
  Object.entries(TOKENS.colour) as [ColourToken, { light: string; dark: string }][],
);

/** The value of a colour token in a theme. */
export function colour(token: ColourToken, theme: Theme): string {
  const entry = COLOURS.get(token);
  if (entry === undefined) {
    throw new Error(`unknown colour token: ${token}`);
  }
  return theme === "light" ? entry.light : entry.dark;
}

/** Every pair in `theme`, with its ratio and whether it meets what it needs. */
export function measure(theme: Theme): Measure[] {
  return PAIRS.map((pair) => {
    const value = ratio(colour(pair.foreground, theme), colour(pair.background, theme));
    const required = REQUIRED[pair.need];
    return {
      ...pair,
      theme,
      ratio: value,
      required,
      passes: required === null || value >= required,
    };
  });
}
