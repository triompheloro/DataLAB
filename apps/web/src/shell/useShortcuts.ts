// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef } from "react";

import { matchShortcut, type ShortcutId } from "./shortcuts.js";

/** Calls `run` with each shell shortcut pressed anywhere on the page. A key already handled by a
 * control (a list, a dialog, an editor) is left to it. */
export function useShortcuts(run: (id: ShortcutId) => void): void {
  const latest = useRef(run);
  latest.current = run;
  useEffect(() => {
    let previous: { key: string; at: number } | null = null;
    const listener = (event: KeyboardEvent) => {
      if (event.defaultPrevented) {
        return;
      }
      const found = matchShortcut(event, previous);
      previous = { key: event.key.toLowerCase(), at: event.timeStamp };
      if (found !== null) {
        event.preventDefault();
        previous = null;
        latest.current(found);
      }
    };
    document.addEventListener("keydown", listener);
    return () => {
      document.removeEventListener("keydown", listener);
    };
  }, []);
}
