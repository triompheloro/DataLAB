// SPDX-License-Identifier: AGPL-3.0-or-later
// What the administration area reads and changes (resources.md, "Users and groups"; FR-WS-020,
// -021). The server refuses all of it to anyone but a platform administrator; the area is only
// offered to them.
import type { components } from "@datalab/api-client";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../data/api.js";
import { useDirectory } from "../sharing/sharing.js";

export type DirectoryUser = components["schemas"]["DirectoryUser"];
export type InvitationRequest = components["schemas"]["InvitationRequest"];

/** Every user, with what only a platform administrator reads of them: the directory, as a
 * platform administrator reads it. */
export const useUsers = useDirectory;

function useUserChange<T, V>(change: (wanted: V) => Promise<T>, keep = true) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSettled: () => client.invalidateQueries({ queryKey: ["directory"] }),
    // An answer with a secret leaves the cache as soon as nothing shows it.
    ...(keep ? {} : { gcTime: 0 }),
  });
}

/** Creates an account; its temporary password is in the answer, this once. */
export function useInvite() {
  return useUserChange(
    (wanted: InvitationRequest) =>
      call(() => api.POST("/api/v1/users/invitations", { body: wanted })),
    false,
  );
}

/** Deactivates or reactivates a user. */
export function useStatusChange() {
  return useUserChange(({ id, active }: { id: string; active: boolean }) =>
    call(() =>
      active
        ? api.POST("/api/v1/users/{user_id}/reactivate", { params: { path: { user_id: id } } })
        : api.POST("/api/v1/users/{user_id}/deactivate", { params: { path: { user_id: id } } }),
    ),
  );
}

/** Gives every object of a user to another active user. */
export function useReassign() {
  return useUserChange(({ id, owner }: { id: string; owner: string }) =>
    call(() =>
      api.POST("/api/v1/users/{user_id}/reassign", {
        params: { path: { user_id: id } },
        body: { owner_id: owner },
      }),
    ),
  );
}
