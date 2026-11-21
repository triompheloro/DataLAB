// SPDX-License-Identifier: AGPL-3.0-or-later
// Recovery from a lost connection (NFR-REL-007; #85, decision 9): while offline, `GET /me` is
// tried every 5 seconds and when the browser says it is online again; the first answer marks
// the connection online and `onRecovered` refreshes the screens.
import { isOnline, subscribeConnection } from "./connection.js";
import { fetchProfile } from "./profile.js";

export const PROBE_INTERVAL_MS = 5000;

export function watchConnection(onRecovered: () => void): () => void {
  let timer: ReturnType<typeof setInterval> | undefined;
  let wasOnline = isOnline();
  const probe = () => {
    fetchProfile().catch(() => undefined);
  };
  const update = () => {
    const now = isOnline();
    if (!now && timer === undefined) {
      timer = setInterval(probe, PROBE_INTERVAL_MS);
    }
    if (now && timer !== undefined) {
      clearInterval(timer);
      timer = undefined;
    }
    if (now && !wasOnline) {
      onRecovered();
    }
    wasOnline = now;
  };
  const unsubscribe = subscribeConnection(update);
  const browserOnline = () => {
    if (!isOnline()) {
      probe();
    }
  };
  window.addEventListener("online", browserOnline);
  update();
  return () => {
    unsubscribe();
    window.removeEventListener("online", browserOnline);
    if (timer !== undefined) {
      clearInterval(timer);
    }
  };
}
