// SPDX-License-Identifier: AGPL-3.0-or-later
// The catalogue object of the open document: its name, folder, etag and what the caller may do,
// the folders above it, and its renaming. An editor reaches the catalogue only through the data
// client (repository.md: an editor does not import the shell).
import type { components } from "@datalab/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../data/api.js";

export type EditorObject = components["schemas"]["CatalogueObject"];

/** The object `id`; `data` is undefined while it loads and after it is gone or not visible. */
export function useObject(id: string) {
  return useQuery({
    queryKey: ["catalogue", "object", id],
    queryFn: () =>
      call(() => api.GET("/api/v1/objects/{object_id}", { params: { path: { object_id: id } } })),
    retry: false,
  });
}

/** A folder and its ancestors, the root's child first. */
export function useFolderPath(folder: string | null) {
  return useQuery({
    queryKey: ["catalogue", "path", folder],
    enabled: folder !== null,
    queryFn: async () => {
      const path: components["schemas"]["Folder"][] = [];
      let next: string | null = folder;
      while (next !== null && path.length < 10) {
        const id: string = next;
        const found = await call(() =>
          api.GET("/api/v1/folders/{folder_id}", { params: { path: { folder_id: id } } }),
        );
        path.unshift(found);
        next = found.parent_id ?? null;
      }
      return path;
    },
  });
}

/** Renames the object; the catalogue is read again afterwards. */
export function useRenameObject() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ object, name }: { object: EditorObject; name: string }) =>
      call(() =>
        api.PATCH("/api/v1/objects/{object_id}", {
          params: { path: { object_id: object.id }, header: { "If-Match": object.etag } },
          body: { name },
        }),
      ),
    onSettled: () => client.invalidateQueries({ queryKey: ["catalogue"] }),
  });
}

/** What the caller may do (authorization.md, "Object permissions"): rename needs edit, share
 * needs manage. */
export function may(object: EditorObject, action: "rename" | "share" | "edit"): boolean {
  const level = object.my_permission;
  return action === "share" ? level === "manage" : level === "edit" || level === "manage";
}
