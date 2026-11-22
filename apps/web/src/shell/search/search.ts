// SPDX-License-Identifier: AGPL-3.0-or-later
// What search reads (resources.md, "Catalogue": `GET /search`). The server answers only with the
// objects the caller may view (FR-NAV-003); nothing here adds an object to its answer.
import { keepPreviousData, useQueries, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api, call } from "../../data/api.js";
import type { CatalogueObject } from "../browser/catalogue.js";

const PAGE = 500;
/** The palette shows the best matches only: 5 per type. */
const PALETTE = 50;

/** `value`, once it has stopped changing for `ms`. */
export function useSettled<T>(value: T, ms = 200): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSettled(value);
    }, ms);
    return () => {
      window.clearTimeout(timer);
    };
  }, [value, ms]);
  return settled;
}

function page(q: string, workspace: string | null, limit: number, cursor?: string) {
  return call(() =>
    api.GET("/api/v1/search", {
      params: { query: { q, workspace_id: workspace ?? undefined, limit, cursor } },
    }),
  );
}

/** The best matches of `q`, for the palette. */
export function usePaletteSearch(q: string) {
  const text = q.trim();
  return useQuery({
    queryKey: ["search", "palette", text],
    enabled: text !== "",
    placeholderData: keepPreviousData,
    queryFn: async () => (await page(text, null, PALETTE)).items,
  });
}

/** Every match of `q`, in one workspace or in all, for the results page. */
export function useSearch(q: string, workspace: string | null) {
  const text = q.trim();
  return useQuery({
    queryKey: ["search", "all", text, workspace],
    enabled: text !== "",
    queryFn: async () => {
      const found: CatalogueObject[] = [];
      let cursor: string | undefined;
      do {
        const answer = await page(text, workspace, PAGE, cursor);
        found.push(...answer.items);
        cursor = answer.next_cursor ?? undefined;
      } while (cursor !== undefined);
      return found;
    },
  });
}

/** The names of the folders `ids`, as far as they are known. */
export function useFolderNames(ids: readonly string[]): Map<string, string> {
  const unique = [...new Set(ids)];
  const answers = useQueries({
    queries: unique.map((id) => ({
      queryKey: ["catalogue", "folder", id],
      queryFn: () =>
        call(() => api.GET("/api/v1/folders/{folder_id}", { params: { path: { folder_id: id } } })),
    })),
  });
  const names = new Map<string, string>();
  for (const answer of answers) {
    if (answer.data !== undefined) {
      names.set(answer.data.id, answer.data.name);
    }
  }
  return names;
}

/** The names of the members of the workspaces `ids`, for the owners of results. */
export function useOwnerNames(ids: readonly string[]): Map<string, string> {
  const unique = [...new Set(ids)];
  const answers = useQueries({
    queries: unique.map((id) => ({
      queryKey: ["catalogue", "members", id],
      queryFn: async () => {
        const found: { principal_id: string; name: string }[] = [];
        let cursor: string | undefined;
        do {
          const answer = await call(() =>
            api.GET("/api/v1/workspaces/{workspace_id}/members", {
              params: { path: { workspace_id: id }, query: { limit: PAGE, cursor } },
            }),
          );
          found.push(...answer.items);
          cursor = answer.next_cursor ?? undefined;
        } while (cursor !== undefined);
        return found;
      },
    })),
  });
  const names = new Map<string, string>();
  for (const answer of answers) {
    for (const member of answer.data ?? []) {
      names.set(member.principal_id, member.name);
    }
  }
  return names;
}
