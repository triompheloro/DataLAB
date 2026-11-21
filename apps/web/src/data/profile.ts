// SPDX-License-Identifier: AGPL-3.0-or-later
// The signed-in user: `GET /me`, `PATCH /me`, sign-out and re-authentication (#85, decision 6).
import type { components } from "@datalab/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "./api.js";
import { goTo, setSession } from "./session.js";

export type Profile = components["schemas"]["Profile"];
export type ProfileChange = components["schemas"]["ProfileChange"];
export type Workspace = components["schemas"]["Workspace"];

export const PROFILE = ["me"] as const;

export function fetchProfile(): Promise<Profile> {
  return call(() => api.GET("/api/v1/me"));
}

export function useProfile() {
  return useQuery({ queryKey: PROFILE, queryFn: fetchProfile });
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

/** End the session. The page then says so and offers to sign in again: going on to sign-in at
 * once would let the identity server's own session sign the same person straight back in. */
export async function signOut(): Promise<void> {
  await call(() => api.POST("/api/v1/auth/logout"));
  setSession("signedOut");
}

/** Sign in again and come back to `returnTo` (authentication.md, "Re-authentication"). */
export async function reauthenticate(returnTo: string): Promise<void> {
  const found = await call(() =>
    api.POST("/api/v1/auth/reauthenticate", { body: { return_to: returnTo } }),
  );
  goTo(found.location);
}
