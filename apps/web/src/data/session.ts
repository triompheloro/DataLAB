// SPDX-License-Identifier: AGPL-3.0-or-later
// The state of the browser session as the shell shows it (authentication.md; #85, decision 6).
import { useSyncExternalStore } from "react";

/** `active`: requests are answered. `ended`: the session expired or was ended elsewhere, shown as
 * a notice. `reauthenticate`: an action needs a recent sign-in, shown as a dialog. `signedOut`:
 * the user signed out; nothing of their data stays on the page. */
export type SessionState = "active" | "ended" | "reauthenticate" | "signedOut";

let state: SessionState = "active";
const listeners = new Set<() => void>();

export function setSession(next: SessionState): void {
  // An ended session stays ended: only a new sign-in, which reloads the page, leaves it. A sign-out
  // still removes the shell when its own `session.ended` event came first (#86).
  const leaves = state !== "ended" || next === "signedOut";
  if (state !== next && state !== "signedOut" && leaves) {
    state = next;
    for (const listener of listeners) {
      listener();
    }
  }
}

export function sessionState(): SessionState {
  return state;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useSession(): SessionState {
  return useSyncExternalStore(subscribe, sessionState);
}

/** For tests: back to an active session. */
export function resetSession(): void {
  state = "active";
  for (const listener of listeners) {
    listener();
  }
}

/** Where the browser lands after signing out, back from the identity server (authentication.md,
 * "Sign-out (#89)"). The page loads nothing of the user's. */
export const SIGNED_OUT_PATH = "/signed-out";

export function onSignedOutPage(): boolean {
  return window.location.pathname === SIGNED_OUT_PATH;
}

/** The page the user is on, as a path of this site to come back to. */
export function currentPath(): string {
  return `${window.location.pathname}${window.location.search}${window.location.hash}`;
}

/** The address that signs in and comes back to `returnTo` (criterion 1). */
export function signInAddress(returnTo: string): string {
  return `/api/v1/auth/start?${new URLSearchParams({ return_to: returnTo }).toString()}`;
}

/** Leave the page for the identity server. */
export function goTo(address: string): void {
  window.location.assign(address);
}
