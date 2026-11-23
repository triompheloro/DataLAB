// SPDX-License-Identifier: AGPL-3.0-or-later
// What the administration area reads and changes (resources.md, "Users and groups"; FR-WS-020,
// -021). The server refuses all of it to anyone but a platform administrator; the area is only
// offered to them.
import type { components } from "@datalab/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../data/api.js";
import { all } from "../browser/catalogue.js";

export type DirectoryUser = components["schemas"]["DirectoryUser"];
export type InvitationRequest = components["schemas"]["InvitationRequest"];

const PAGE = 500;
// Under the directory's key, so that the people pickers see the change as well.
const USERS = ["directory", "users"] as const;

/** Every user, with what only a platform administrator reads of them. */
export function useUsers() {
  return useQuery({
    queryKey: USERS,
    queryFn: () =>
      all((cursor) =>
        call(() => api.GET("/api/v1/users", { params: { query: { limit: PAGE, cursor } } })),
      ),
  });
}

function useUserChange<T, V>(change: (wanted: V) => Promise<T>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSettled: () => client.invalidateQueries({ queryKey: ["directory"] }),
  });
}

/** Creates an account; its temporary password is in the answer, this once. */
export function useInvite() {
  return useUserChange((wanted: InvitationRequest) =>
    call(() => api.POST("/api/v1/users/invitations", { body: wanted })),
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
