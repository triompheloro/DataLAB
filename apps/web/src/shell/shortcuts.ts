// SPDX-License-Identifier: AGPL-3.0-or-later
// The shell's keyboard shortcuts (FR-NAV-008; design-system.md, "Interaction rules"; #85,
// decision 11). One table both registers them and fills the help panel.
import type { MessageKey } from "../i18n/catalogue.js";

export type ShortcutId = "help" | "search" | "home" | "sideBar";

/** A key of a shortcut: a letter, or a named key whose label is translated. */
export type Key = { letter: string } | { named: "mod" | "question" };

export interface Shortcut {
  id: ShortcutId;
  /** Pressed together, or, with `sequence`, one after the other. */
  keys: readonly Key[];
  sequence?: boolean;
  description: MessageKey;
  /** Also while typing in a field. */
  inFields?: boolean;
}

export const SHORTCUTS: readonly Shortcut[] = [
  { id: "help", keys: [{ named: "question" }], description: "shortcuts.help" },
  {
    id: "search",
    keys: [{ named: "mod" }, { letter: "K" }],
    description: "shortcuts.search",
    inFields: true,
  },
  {
    id: "home",
    keys: [{ letter: "G" }, { letter: "H" }],
    sequence: true,
    description: "shortcuts.home",
  },
  { id: "sideBar", keys: [{ named: "mod" }, { letter: "B" }], description: "shortcuts.sideBar" },
];

/** A second key of a sequence counts within this time of the first. */
export const SEQUENCE_MS = 1500;

export function isMac(): boolean {
  return /Mac|iPhone|iPad/u.test(navigator.platform);
}

/** Whether the key goes to a field the user types in. */
export function typing(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return (
    target.isContentEditable ||
    target.closest("input, textarea, select, [role='textbox'], [role='combobox']") !== null
  );
}

function modifier(event: KeyboardEvent): boolean {
  return isMac() ? event.metaKey : event.ctrlKey;
}

/** The shortcut a key press makes, given the key pressed just before (for sequences). */
export function matchShortcut(
  event: KeyboardEvent,
  previous: { key: string; at: number } | null,
): ShortcutId | null {
  const key = event.key.toLowerCase();
  const inField = typing(event.target);
  if (modifier(event) && !event.altKey && !event.shiftKey) {
    if (key === "k") {
      return "search";
    }
    if (key === "b" && !inField) {
      return "sideBar";
    }
    return null;
  }
  if (inField || event.ctrlKey || event.metaKey || event.altKey) {
    return null;
  }
  if (event.key === "?") {
    return "help";
  }
  if (key === "h" && previous?.key === "g" && event.timeStamp - previous.at <= SEQUENCE_MS) {
    return "home";
  }
  return null;
}
