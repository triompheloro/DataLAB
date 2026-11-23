// SPDX-License-Identifier: AGPL-3.0-or-later
// What the members tab and the share dialog read and change (resources.md, "Users and groups",
// "Workspaces", `…/permissions`): the people and groups the caller may know of, the workspace's
// members and roles (FR-WS-023), and the direct grants on a folder or an object (FR-WS-032). The
// server decides every change; these only choose what the screens offer.
import type { components } from "@datalab/api-client";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../data/api.js";
import { isNotFound } from "../../data/problem.js";
import { PROFILE } from "../../data/profile.js";
import { all, keys } from "../browser/catalogue.js";

export type DirectoryUser = components["schemas"]["DirectoryUser"];
export type Group = components["schemas"]["Group"];
export type Member = components["schemas"]["Member"];
export type Grant = components["schemas"]["GrantItem"];
export type Role = Member["role"];
export type Level = Grant["level"];
export type Principal = { id: string; type: "user" | "group" };
export type Target = { kind: "folder" | "object"; id: string };

export const ROLES: readonly Role[] = ["viewer", "editor", "administrator"];
export const LEVELS: readonly Level[] = ["view", "edit", "manage"];
/** authorization.md, "Workspace roles": the level each role gives on everything in it. */
export const ROLE_LEVEL = new Map<Role, Level>([
  ["viewer", "view"],
  ["editor", "edit"],
  ["administrator", "manage"],
]);

const PAGE = 500;

/** The people the caller may know of: everyone for a platform administrator, otherwise those
 * who share a workspace with them. */
export function useDirectory() {
  return useQuery({
    queryKey: ["directory", "users"],
    queryFn: () =>
      all((cursor) =>
        call(() => api.GET("/api/v1/users", { params: { query: { limit: PAGE, cursor } } })),
      ),
  });
}

/** Every group for a platform administrator; the caller's own groups otherwise. */
export function useGroups() {
  return useQuery({
    queryKey: ["directory", "groups"],
    queryFn: () =>
      all((cursor) =>
        call(() => api.GET("/api/v1/groups", { params: { query: { limit: PAGE, cursor } } })),
      ),
  });
}

/** Adds a member or changes a role; removes a member. The caller's own role may have changed,
 * so the profile is read again with the members. */
export function useMemberChanges(workspace: string) {
  const client = useQueryClient();
  const settled = async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey: keys.members(workspace) }),
      client.invalidateQueries({ queryKey: PROFILE }),
    ]);
  };
  const put = useMutation({
    mutationFn: ({ principal, role }: { principal: Principal; role: Role }) =>
      call(() =>
        api.PUT("/api/v1/workspaces/{workspace_id}/members/{principal_id}", {
          params: { path: { workspace_id: workspace, principal_id: principal.id } },
          body: { principal_type: principal.type, role },
        }),
      ),
    onSettled: settled,
  });
  const remove = useMutation({
    mutationFn: (principal: string) =>
      call(() =>
        api.DELETE("/api/v1/workspaces/{workspace_id}/members/{principal_id}", {
          params: { path: { workspace_id: workspace, principal_id: principal } },
        }),
      ),
    onSettled: settled,
  });
  return { put, remove };
}

const grantsKey = (target: Target) => [...keys.all, "grants", target.kind, target.id] as const;

function readGrants(target: Target) {
  return target.kind === "folder"
    ? call(() =>
        api.GET("/api/v1/folders/{folder_id}/permissions", {
          params: { path: { folder_id: target.id } },
        }),
      )
    : call(() =>
        api.GET("/api/v1/objects/{object_id}/permissions", {
          params: { path: { object_id: target.id } },
        }),
      );
}

/** The direct grants on a folder or an object, with the version they replace. */
export function useGrants(target: Target) {
  return useQuery({ queryKey: grantsKey(target), queryFn: () => readGrants(target) });
}

/** The grants of each enclosing folder; `null` for one the caller may not read (#126). */
export function useFolderGrants(folders: readonly string[]) {
  return useQueries({
    queries: folders.map((id) => ({
      queryKey: grantsKey({ kind: "folder", id }),
      queryFn: async () => {
        try {
          return await readGrants({ kind: "folder", id });
        } catch (error) {
          if (isNotFound(error)) {
            return null;
          }
          throw error;
        }
      },
    })),
  });
}

/** Replaces the direct grants, against the version read. */
export function useSetGrants(target: Target) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ items, etag }: { items: Grant[]; etag: string }) =>
      target.kind === "folder"
        ? call(() =>
            api.PUT("/api/v1/folders/{folder_id}/permissions", {
              params: { path: { folder_id: target.id }, header: { "If-Match": etag } },
              body: { items },
            }),
          )
        : call(() =>
            api.PUT("/api/v1/objects/{object_id}/permissions", {
              params: { path: { object_id: target.id }, header: { "If-Match": etag } },
              body: { items },
            }),
          ),
    onSettled: () => client.invalidateQueries({ queryKey: keys.all }),
  });
}
