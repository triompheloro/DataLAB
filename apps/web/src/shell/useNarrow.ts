// SPDX-License-Identifier: AGPL-3.0-or-later
import { TOKENS } from "@datalab/ui";
import { useSyncExternalStore } from "react";

/** Under the medium breakpoint (768 px) the side bar is a drawer (design-system.md, "Breakpoints"). */
const QUERY = `(max-width: ${String(TOKENS.breakpoint.medium - 0.02)}px)`;

function subscribe(listener: () => void): () => void {
  const list = window.matchMedia(QUERY);
  list.addEventListener("change", listener);
  return () => {
    list.removeEventListener("change", listener);
  };
}

export function useNarrow(): boolean {
  return useSyncExternalStore(subscribe, () => window.matchMedia(QUERY).matches);
}
