// SPDX-License-Identifier: AGPL-3.0-or-later
// What the user settings read and change (resources.md, "Session and profile"): the user's own
// sessions (FR-WS-005) and personal API tokens (FR-WS-007). A token's value comes only in the
// answer that creates it; it is never kept in the query cache.
import type { components } from "@datalab/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../data/api.js";

export type Session = components["schemas"]["Session"];
export type Token = components["schemas"]["Token"];
export type TokenRequest = components["schemas"]["TokenRequest"];
export type Scope = Token["scopes"][number];

export const SCOPES: readonly Scope[] = ["read", "write", "run", "admin"];

const SESSIONS = ["settings", "sessions"] as const;
const TOKENS = ["settings", "tokens"] as const;

export function useSessions() {
  return useQuery({
    queryKey: SESSIONS,
    queryFn: async () => (await call(() => api.GET("/api/v1/me/sessions"))).items,
  });
}

export function useRevokeSession() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      call(() =>
        api.DELETE("/api/v1/me/sessions/{session_id}", { params: { path: { session_id: id } } }),
      ),
    onSettled: () => client.invalidateQueries({ queryKey: SESSIONS }),
  });
}

export function useTokens() {
  return useQuery({
    queryKey: TOKENS,
    queryFn: async () => (await call(() => api.GET("/api/v1/me/tokens"))).items,
  });
}

/** Creates a token; its value is in the mutation's answer only, for the caller to show once. */
export function useCreateToken() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (wanted: TokenRequest) =>
      call(() => api.POST("/api/v1/me/tokens", { body: wanted })),
    // The answer holds the value: dropped as soon as nothing shows it.
    gcTime: 0,
    onSettled: () => client.invalidateQueries({ queryKey: TOKENS }),
  });
}

export function useRevokeToken() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      call(() =>
        api.DELETE("/api/v1/me/tokens/{token_id}", { params: { path: { token_id: id } } }),
      ),
    onSettled: () => client.invalidateQueries({ queryKey: TOKENS }),
  });
}
