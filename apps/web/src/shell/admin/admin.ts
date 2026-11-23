// SPDX-License-Identifier: AGPL-3.0-or-later
// What the administration area reads and changes (resources.md, "Users and groups"; FR-WS-020,
// -021). The server refuses all of it to anyone but a platform administrator; the area is only
// offered to them.
import type { components } from "@datalab/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../data/api.js";
import { PROFILE } from "../../data/profile.js";
import { all } from "../browser/catalogue.js";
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

export type Group = components["schemas"]["Group"];
export type AdminWorkspace = components["schemas"]["AdminWorkspace"];
export type WorkspaceCreation = components["schemas"]["PlatformSettings"]["workspace_creation"];

const PAGE = 500;
const members = (group: string) => ["directory", "groups", group, "members"] as const;

/** Every group, local and from the identity provider: the groups as a platform administrator
 * reads them. */
export { useGroups } from "../sharing/sharing.js";

/** The members of a group. */
export function useGroupMembers(group: string) {
  return useQuery({
    queryKey: members(group),
    queryFn: () =>
      all((cursor) =>
        call(() =>
          api.GET("/api/v1/groups/{group_id}/members", {
            params: { path: { group_id: group }, query: { limit: PAGE, cursor } },
          }),
        ),
      ),
  });
}

/** Creates, renames and deletes a local group; adds and removes its members. Every change reads
 * the directory again, and the workspaces' administrators, which name groups. */
export function useGroupChanges() {
  const client = useQueryClient();
  const settled = () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["directory"] }),
      client.invalidateQueries({ queryKey: ["administration", "workspaces"] }),
    ]);
  const create = useMutation({
    mutationFn: (name: string) => call(() => api.POST("/api/v1/groups", { body: { name } })),
    onSettled: settled,
  });
  const rename = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) =>
      call(() =>
        api.PATCH("/api/v1/groups/{group_id}", {
          params: { path: { group_id: id } },
          body: { name },
        }),
      ),
    onSettled: settled,
  });
  const remove = useMutation({
    mutationFn: (id: string) =>
      call(() => api.DELETE("/api/v1/groups/{group_id}", { params: { path: { group_id: id } } })),
    onSettled: settled,
  });
  const membership = useMutation({
    mutationFn: ({ group, user, add }: { group: string; user: string; add: boolean }) => {
      const params = { params: { path: { group_id: group, user_id: user } } };
      return call(() =>
        add
          ? api.PUT("/api/v1/groups/{group_id}/members/{user_id}", params)
          : api.DELETE("/api/v1/groups/{group_id}/members/{user_id}", params),
      );
    },
    onSettled: settled,
  });
  return { create, rename, remove, membership };
}

/** Every workspace with its administrators and number of members; never its content. */
export function useAdminWorkspaces() {
  return useQuery({
    queryKey: ["administration", "workspaces"],
    queryFn: () =>
      all((cursor) =>
        call(() =>
          api.GET("/api/v1/admin/workspaces", { params: { query: { limit: PAGE, cursor } } }),
        ),
      ),
  });
}

const SETTINGS = ["administration", "settings"] as const;

/** The platform settings, with their version. */
export function usePlatformSettings() {
  return useQuery({
    queryKey: SETTINGS,
    queryFn: () => call(() => api.GET("/api/v1/admin/settings")),
  });
}

/** Changes who may create workspaces, from the version read: a change made meanwhile by another
 * administrator is refused (412) instead of overwritten. Everyone's profile follows the setting,
 * so the caller's own is read again. */
export function useWorkspaceCreation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ value, etag }: { value: WorkspaceCreation; etag: string }) =>
      call(() =>
        api.PATCH("/api/v1/admin/settings", {
          params: { header: { "if-match": etag } },
          body: { workspace_creation: value },
        }),
      ),
    onSettled: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: SETTINGS }),
        client.invalidateQueries({ queryKey: PROFILE }),
      ]);
    },
  });
}
