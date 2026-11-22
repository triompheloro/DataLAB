// SPDX-License-Identifier: AGPL-3.0-or-later
// The commands of the current screen, offered by the search palette under its results
// (screens-shell.md, SCR-SHELL-04; design-system.md, "Command palette"). A screen registers the
// commands the user may run there; the palette lists them and runs the one chosen.
import type { IconName } from "@datalab/ui";
import { useEffect, useSyncExternalStore } from "react";

export interface Command {
  id: string;
  /** Translated: the palette shows it as it is. */
  label: string;
  icon?: IconName;
  run: () => void;
}

const NONE: readonly Command[] = [];
let current: readonly Command[] = NONE;
const listeners = new Set<() => void>();

function publish(commands: readonly Command[]): void {
  current = commands;
  for (const listener of listeners) {
    listener();
  }
}

/** Offers `commands` while the calling screen is shown. Pass a stable (memoised) list. */
export function useCommands(commands: readonly Command[]): void {
  useEffect(() => {
    publish(commands);
    return () => {
      if (current === commands) {
        publish(NONE);
      }
    };
  }, [commands]);
}

/** The commands of the screen shown now. */
export function useScreenCommands(): readonly Command[] {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    () => current,
  );
}
