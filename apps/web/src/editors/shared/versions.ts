// SPDX-License-Identifier: AGPL-3.0-or-later
// What the frame asks of the server about a document's versions: the history, a version's
// content, the comparison with the draft, the validation, publishing, discarding and restoring
// (WP-M1-40, WP-M1-41; FR-VER-001 to FR-VER-003). Restore and discard are commands the sync
// service carries out: the answer is 202 and the command is read until it is done.
import type { components } from "@datalab/api-client";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../data/api.js";
import { ApiError } from "../../data/problem.js";

export type Version = components["schemas"]["Version"];
export type Change = components["schemas"]["Change"];
export type Problem = components["schemas"]["Problem"];
type Command = components["schemas"]["Command"];

/** Where the document stands against what viewers read. */
export type DraftState = "draft" | "published" | "unpublished";

const PAGE = 50;
const REFRESH_MS = 10_000;
const POLL_MS = 250;
const POLL_LIMIT = 120;
const LATER_MS = [10_000, 30_000];

const keys = {
  all: (id: string) => ["document", id] as const,
  versions: (id: string) => ["document", id, "versions"] as const,
  state: (id: string) => ["document", id, "state"] as const,
};

/** The history, newest first, a page at a time. */
export function useVersions(id: string, enabled: boolean) {
  return useInfiniteQuery({
    queryKey: keys.versions(id),
    enabled,
    retry: false,
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      call(() =>
        api.GET("/api/v1/documents/{document_id}/versions", {
          params: { path: { document_id: id }, query: { limit: PAGE, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
}

/** The names of the people of the directory, by identifier, for the authors of versions. */
export function useAuthors(enabled: boolean) {
  return useQuery({
    queryKey: ["document", "authors"],
    enabled,
    staleTime: 60_000,
    queryFn: async () => {
      const page = await call(() =>
        api.GET("/api/v1/users", { params: { query: { limit: 500 } } }),
      );
      return new Map(page.items.map((user) => [user.id, user.display_name]));
    },
  });
}

/** The content of version `number`, as the server materialises it. */
export function useVersionContent(id: string, number: number | null) {
  return useQuery({
    queryKey: [...keys.all(id), "content", number],
    enabled: number !== null,
    retry: false,
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/documents/{document_id}/content", {
          params: { path: { document_id: id }, query: { version: String(number) } },
        }),
      ),
  });
}

/** The published content, which viewers read instead of connecting to the sync service
 * (FR-COLLAB-010; collaboration.md: readers never touch the CRDT). Read again every few seconds,
 * so that a publication shows without reloading. */
export function usePublishedContent(id: string, enabled: boolean) {
  return useQuery({
    queryKey: [...keys.all(id), "published-content"],
    enabled,
    retry: false,
    refetchInterval: REFRESH_MS / 2,
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/documents/{document_id}/content", {
          params: { path: { document_id: id } },
        }),
      ),
  });
}

/** What differs between the draft and version `number`, from the draft to the version. */
export function useComparison(id: string, number: number | null, enabled: boolean) {
  return useQuery({
    queryKey: [...keys.all(id), "diff", number],
    enabled: enabled && number !== null,
    retry: false,
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/documents/{document_id}/versions/{number}/diff", {
          params: {
            path: { document_id: id, number: number ?? 0 },
            query: { against: "draft" },
          },
        }),
      ),
  });
}

/**
 * `draft` before the first publication; otherwise `published` when the draft holds what viewers
 * read, `unpublished` when it differs. Read again every few seconds: editors change the draft
 * all the time, and a restore or a publication from another browser changes it as well.
 */
export function useDraftState(id: string, enabled: boolean): DraftState | undefined {
  const state = useQuery({
    queryKey: keys.state(id),
    enabled,
    retry: false,
    refetchInterval: REFRESH_MS,
    queryFn: async (): Promise<DraftState> => {
      const page = await call(() =>
        api.GET("/api/v1/documents/{document_id}/versions", {
          params: { path: { document_id: id }, query: { limit: 1 } },
        }),
      );
      const published = page.published_number;
      if (published === null) return "draft";
      const diff = await call(() =>
        api.GET("/api/v1/documents/{document_id}/versions/{number}/diff", {
          params: { path: { document_id: id, number: published }, query: { against: "draft" } },
        }),
      );
      return diff.changes.length === 0 ? "published" : "unpublished";
    },
  });
  return state.data;
}

/** Makes every reading of the document's versions stale: after a publication or a restore. */
export function useRefreshVersions(id: string) {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: keys.all(id) });
}

/** The command of a restore or a discard, read until the sync service has handled it. */
async function settled(id: string, started: Command): Promise<Command> {
  let command = started;
  for (let tries = 0; command.state === "pending" && tries < POLL_LIMIT; tries += 1) {
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    const found = command;
    command = await call(() =>
      api.GET("/api/v1/documents/{document_id}/commands/{command_id}", {
        params: { path: { document_id: id, command_id: found.id } },
      }),
    );
  }
  if (command.state === "failed" || command.state === "pending") {
    throw new CommandFailed(command.reason ?? "pending", command.state === "pending");
  }
  return command;
}

/** A restore or a discard the sync service could not carry out (the draft is then unchanged), or
 * had not answered when the wait ended (`pending`: it may still be carried out). */
export class CommandFailed extends Error {
  /** `pending`: the sync service has not answered yet; the command may still land. */
  constructor(
    readonly reason: string,
    readonly pending = false,
  ) {
    super(reason);
    this.name = "CommandFailed";
  }
}

/** After a command whose wait ended: it may still land, so what is shown is read again later. */
function useLaterRefresh(id: string) {
  const refresh = useRefreshVersions(id);
  return (error: unknown) => {
    if (error instanceof CommandFailed && error.pending) {
      for (const delay of LATER_MS) {
        setTimeout(() => void refresh(), delay);
      }
    }
  };
}

export function useRestore(id: string) {
  const refresh = useRefreshVersions(id);
  const later = useLaterRefresh(id);
  return useMutation({
    mutationFn: async (number: number) =>
      settled(
        id,
        await call(() =>
          api.POST("/api/v1/documents/{document_id}/versions/{number}/restore", {
            params: { path: { document_id: id, number } },
          }),
        ),
      ),
    onError: later,
    onSettled: refresh,
  });
}

export function useDiscard(id: string) {
  const refresh = useRefreshVersions(id);
  const later = useLaterRefresh(id);
  return useMutation({
    mutationFn: async () =>
      settled(
        id,
        await call(() =>
          api.POST("/api/v1/documents/{document_id}/discard-changes", {
            params: { path: { document_id: id } },
          }),
        ),
      ),
    onError: later,
    onSettled: refresh,
  });
}

/** What publishing did: the problems that refused it, or the version it made. `refreshing` is
 * true when the kind's effect started a refresh that is not finished (202). */
export type Publication = { problems: Problem[] } | { problems: []; refreshing: boolean };

export function usePublish(id: string) {
  const refresh = useRefreshVersions(id);
  return useMutation({
    mutationFn: async (): Promise<Publication> => {
      const checked = await call(() =>
        api.POST("/api/v1/documents/{document_id}/validate", {
          params: { path: { document_id: id } },
        }),
      );
      if (checked.problems.length > 0) return { problems: checked.problems };
      try {
        const published = await api.POST("/api/v1/documents/{document_id}/publish", {
          params: { path: { document_id: id } },
        });
        if (published.response.status === 202) return { problems: [], refreshing: true };
        await call(() => Promise.resolve(published));
        return { problems: [], refreshing: false };
      } catch (error) {
        // The draft changed between the check and the publication: say what refuses it now.
        if (error instanceof ApiError && error.problem.status === 422) {
          const again = await call(() =>
            api.POST("/api/v1/documents/{document_id}/validate", {
              params: { path: { document_id: id } },
            }),
          );
          if (again.problems.length > 0) return { problems: again.problems };
        }
        throw error;
      }
    },
    onSettled: refresh,
  });
}
