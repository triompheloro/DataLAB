// SPDX-License-Identifier: AGPL-3.0-or-later
// The signed-in user: `GET /me`, `PATCH /me`, sign-out and re-authentication (#85, decision 6).
import type { components } from "@datalab/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { clearDocumentCopies } from "../doc/storage.js";
import { api, call } from "./api.js";
import { goTo, setSession } from "./session.js";

export type Profile = components["schemas"]["Profile"];
export type ProfileChange = components["schemas"]["ProfileChange"];
export type Workspace = components["schemas"]["Workspace"];

export const PROFILE = ["me"] as const;

export function fetchProfile(): Promise<Profile> {
  return call(() => api.GET("/api/v1/me"));
}

/** The signed-in user; not asked for when `enabled` is false (the signed-out page). */
export function useProfile(enabled = true) {
  return useQuery({ queryKey: PROFILE, queryFn: fetchProfile, enabled });
}

/** Change the user's own settings; the shell applies the answer at once (FR-NAV-006, -007). */
export function useChangeProfile() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (change: ProfileChange) => call(() => api.PATCH("/api/v1/me", { body: change })),
    onSuccess: (profile) => {
      client.setQueryData(PROFILE, profile);
    },
  });
}

/** End the session, then go where the answer says: the identity server ends its own session and
 * sends the browser to the signed-out page (authentication.md, "Sign-out (#89)"). The shell and
 * the user's data leave the page at once. */
export async function signOut(): Promise<void> {
  const ended = await call(() => api.POST("/api/v1/auth/logout"));
  // The browser's copies of the user's documents do not outlive their session (T-NET-02).
  await clearDocumentCopies().catch(() => undefined);
  setSession("signedOut");
  goTo(ended.location);
}

/** Sign in again and come back to `returnTo` (authentication.md, "Re-authentication"). */
export async function reauthenticate(returnTo: string): Promise<void> {
  const found = await call(() =>
    api.POST("/api/v1/auth/reauthenticate", { body: { return_to: returnTo } }),
  );
  goTo(found.location);
}
