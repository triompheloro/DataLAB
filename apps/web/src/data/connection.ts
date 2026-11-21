// SPDX-License-Identifier: AGPL-3.0-or-later
// Whether the server can be reached (NFR-REL-007; #85, decision 9). A request without an answer
// sets it offline; the browser's `online` event or any answer sets it back.
import { useSyncExternalStore } from "react";

let online = true;
const listeners = new Set<() => void>();

function set(value: boolean): void {
  if (online !== value) {
    online = value;
    for (const listener of listeners) {
      listener();
    }
  }
}

export function markOffline(): void {
  set(false);
}

export function markOnline(): void {
  set(true);
}

export function isOnline(): boolean {
  return online;
}

export function subscribeConnection(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** True while the server answers. */
export function useOnline(): boolean {
  return useSyncExternalStore(subscribeConnection, isOnline);
}
