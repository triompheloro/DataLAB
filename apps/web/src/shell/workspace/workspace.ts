// SPDX-License-Identifier: AGPL-3.0-or-later
// What the workspace settings and the creation dialog read and change (resources.md,
// "Workspaces"): the recycle bin (FR-VER-004) and the creation of a workspace (FR-WS-022). The
// server decides who sees, restores and purges what: an administrator everything, an editor what
// they own.
import type { components } from "@datalab/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../data/api.js";
import { PROFILE } from "../../data/profile.js";
import { all, keys } from "../browser/catalogue.js";

export type BinItem = components["schemas"]["BinItem"];
export type WorkspaceRequest = components["schemas"]["WorkspaceRequest"];

const PAGE = 500;
// Under the catalogue's key: every change of the browser, and every live reload, reads it again.
const bin = (workspace: string) => [...keys.all, "bin", workspace] as const;

/** Everything in the workspace's recycle bin the caller may restore, the last deleted first. */
export function useRecycleBin(workspace: string) {
  return useQuery({
    queryKey: bin(workspace),
    queryFn: async () => {
      const items = await all((cursor) =>
        call(() =>
          api.GET("/api/v1/workspaces/{workspace_id}/recycle-bin", {
            params: { path: { workspace_id: workspace }, query: { limit: PAGE, cursor } },
          }),
        ),
      );
      return items.sort((a, b) => b.deleted_at.localeCompare(a.deleted_at));
    },
  });
}

/** Restores or purges an item; the bin and the browser's listings are read again after. */
function useBinChange(change: (id: string) => Promise<unknown>, workspace: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSettled: async () => {
      await client.invalidateQueries({ queryKey: keys.all });
    },
  });
}

export function useRestore(workspace: string) {
  return useBinChange(
    (id) =>
      call(() =>
        api.POST("/api/v1/objects/{object_id}/restore", { params: { path: { object_id: id } } }),
      ),
    workspace,
  );
}

export function usePurge(workspace: string) {
  return useBinChange(
    (id) =>
      call(() =>
        api.DELETE("/api/v1/objects/{object_id}/purge", { params: { path: { object_id: id } } }),
      ),
    workspace,
  );
}

/** Creates a workspace; its creator is its administrator, so the profile is read again. */
export function useCreateWorkspace() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (wanted: WorkspaceRequest) =>
      (await call(() => api.POST("/api/v1/workspaces", { body: wanted }))) as { id: string },
    onSuccess: () => client.invalidateQueries({ queryKey: PROFILE }),
  });
}
