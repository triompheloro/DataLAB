// SPDX-License-Identifier: AGPL-3.0-or-later
// What the workspace browser reads and changes, through the catalogue operations of resources.md
// ("Catalogue", "Session and profile", "Workspaces"). The server decides every change; the
// permission each item carries only chooses which entries the menus show.
import type { components } from "@datalab/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { api, call } from "../../data/api.js";

export type CatalogueObject = components["schemas"]["CatalogueObject"];
export type Folder = components["schemas"]["Folder"];
export type Member = components["schemas"]["Member"];

const PAGE = 500;

/** Every page of a listing: a folder holds few enough items to show them all. */
export async function all<T>(
  read: (cursor: string | undefined) => Promise<{ items: T[]; next_cursor?: string | null }>,
): Promise<T[]> {
  const found: T[] = [];
  let cursor: string | undefined;
  do {
    const page = await read(cursor);
    found.push(...page.items);
    cursor = page.next_cursor ?? undefined;
  } while (cursor !== undefined);
  return found;
}

export const keys = {
  all: ["catalogue"] as const,
  folders: (workspace: string, parent: string | null) =>
    ["catalogue", "folders", workspace, parent] as const,
  folder: (id: string) => ["catalogue", "folder", id] as const,
  objects: (workspace: string, folder: string | null) =>
    ["catalogue", "objects", workspace, folder] as const,
  favourites: ["catalogue", "favourites"] as const,
  members: (workspace: string) => ["catalogue", "members", workspace] as const,
};

/** The sub-folders of `parent`, or of the root. */
export function useFolders(workspace: string, parent: string | null, enabled = true) {
  return useQuery({
    queryKey: keys.folders(workspace, parent),
    enabled,
    queryFn: () =>
      all((cursor) =>
        call(() =>
          api.GET("/api/v1/folders", {
            params: {
              query: {
                workspace_id: workspace,
                parent_id: parent ?? undefined,
                limit: PAGE,
                cursor,
              },
            },
          }),
        ),
      ),
  });
}

/** A folder and its ancestors, the root's child first: the breadcrumb. */
export function usePath(folder: string | null) {
  return useQuery({
    queryKey: ["catalogue", "path", folder],
    enabled: folder !== null,
    queryFn: async () => {
      const path: Folder[] = [];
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

/** The objects of a folder, or of the root. */
export function useObjects(workspace: string, folder: string | null) {
  return useQuery({
    queryKey: keys.objects(workspace, folder),
    queryFn: () =>
      all((cursor) =>
        call(() =>
          api.GET("/api/v1/objects", {
            params: {
              query: { workspace_id: workspace, folder_id: folder ?? "root", limit: PAGE, cursor },
            },
          }),
        ),
      ),
  });
}

export function useFavourites() {
  return useQuery({
    queryKey: keys.favourites,
    queryFn: async () => {
      const found = await all((cursor) =>
        call(() =>
          api.GET("/api/v1/me/favourites", { params: { query: { limit: PAGE, cursor } } }),
        ),
      );
      return new Set(found.map((item) => item.id));
    },
  });
}

/** The members of a workspace, for the owners' names. */
export function useMembers(workspace: string) {
  return useQuery({
    queryKey: keys.members(workspace),
    queryFn: () =>
      all((cursor) =>
        call(() =>
          api.GET("/api/v1/workspaces/{workspace_id}/members", {
            params: { path: { workspace_id: workspace }, query: { limit: PAGE, cursor } },
          }),
        ),
      ),
  });
}

/** An item of the browser: a folder or an object. */
export type Item =
  | { kind: "folder"; id: string; name: string; etag: string; permission: string; value: Folder }
  | {
      kind: "object";
      id: string;
      name: string;
      etag: string;
      permission: string | null;
      value: CatalogueObject;
    };

export const asItem = {
  folder: (value: Folder): Item => ({
    kind: "folder",
    id: value.id,
    name: value.name,
    etag: value.etag,
    permission: value.my_permission,
    value,
  }),
  object: (value: CatalogueObject): Item => ({
    kind: "object",
    id: value.id,
    name: value.name,
    etag: value.etag,
    permission: value.my_permission ?? null,
    value,
  }),
};

/** What the caller may do with an item (authorization.md, "Object permissions"): rename needs
 * edit on an object and manage on a folder; move, delete and share need manage. */
export function may(item: Item, action: "rename" | "move" | "delete" | "share"): boolean {
  const level = item.permission;
  if (action === "rename" && item.kind === "object") {
    return level === "edit" || level === "manage";
  }
  return level === "manage";
}

/** Rename, move, delete, restore, favourite and create; every change reloads the catalogue. */
export function useChanges() {
  const client = useQueryClient();
  // Stable, so that the event stream that calls it stays open across renders.
  const reload = useCallback(() => client.invalidateQueries({ queryKey: keys.all }), [client]);
  const ifMatch = (item: Item) => ({ header: { "If-Match": item.etag } });

  const change = async (
    item: Item,
    body: { name?: string; place?: string | null },
  ): Promise<void> => {
    await (item.kind === "folder"
      ? call(() =>
          api.PATCH("/api/v1/folders/{folder_id}", {
            params: { path: { folder_id: item.id }, ...ifMatch(item) },
            body: {
              ...(body.name === undefined ? {} : { name: body.name }),
              ...(body.place === undefined ? {} : { parent_id: body.place }),
            },
          }),
        )
      : call(() =>
          api.PATCH("/api/v1/objects/{object_id}", {
            params: { path: { object_id: item.id }, ...ifMatch(item) },
            body: {
              ...(body.name === undefined ? {} : { name: body.name }),
              ...(body.place === undefined ? {} : { folder_id: body.place }),
            },
          }),
        ));
  };

  const remove = (item: Item) =>
    item.kind === "folder"
      ? call(() =>
          api.DELETE("/api/v1/folders/{folder_id}", {
            params: { path: { folder_id: item.id }, ...ifMatch(item) },
          }),
        )
      : call(() =>
          api.DELETE("/api/v1/objects/{object_id}", {
            params: { path: { object_id: item.id }, ...ifMatch(item) },
          }),
        );

  return {
    rename: useMutation({
      mutationFn: ({ item, name }: { item: Item; name: string }) => change(item, { name }),
      onSettled: reload,
    }),
    move: useMutation({
      mutationFn: async ({ items, into }: { items: readonly Item[]; into: string | null }) => {
        for (const item of items) {
          await change(item, { place: into });
        }
      },
      onSettled: reload,
    }),
    remove: useMutation({
      mutationFn: async (items: readonly Item[]) => {
        for (const item of items) {
          await remove(item);
        }
      },
      onSettled: reload,
    }),
    restore: useMutation({
      mutationFn: async (ids: readonly string[]) => {
        for (const id of ids) {
          await call(() =>
            api.POST("/api/v1/objects/{object_id}/restore", {
              params: { path: { object_id: id } },
            }),
          );
        }
      },
      onSettled: reload,
    }),
    favourite: useMutation({
      mutationFn: ({ id, on }: { id: string; on: boolean }) =>
        call(() =>
          on
            ? api.PUT("/api/v1/me/favourites/{object_id}", { params: { path: { object_id: id } } })
            : api.DELETE("/api/v1/me/favourites/{object_id}", {
                params: { path: { object_id: id } },
              }),
        ),
      onSettled: reload,
    }),
    createFolder: useMutation({
      mutationFn: (wanted: { workspace: string; parent: string | null; name: string }) =>
        call(() =>
          api.POST("/api/v1/folders", {
            body: { workspace_id: wanted.workspace, parent_id: wanted.parent, name: wanted.name },
          }),
        ),
      onSettled: reload,
    }),
    reload,
  };
}
