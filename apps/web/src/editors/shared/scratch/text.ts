// SPDX-License-Identifier: AGPL-3.0-or-later
import type * as Y from "yjs";

/** Makes `text` equal `next` with the smallest change: what is common at both ends stays. */
export function setText(text: Y.Text, next: string): void {
  const current = text.toJSON();
  let start = 0;
  while (start < current.length && start < next.length && current[start] === next[start]) {
    start += 1;
  }
  let end = 0;
  while (
    end < current.length - start &&
    end < next.length - start &&
    current[current.length - 1 - end] === next[next.length - 1 - end]
  ) {
    end += 1;
  }
  const removed = current.length - start - end;
  if (removed > 0) text.delete(start, removed);
  const added = next.slice(start, next.length - end);
  if (added !== "") text.insert(start, added);
}
