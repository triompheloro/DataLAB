// SPDX-License-Identifier: AGPL-3.0-or-later
// The query cache of server data (conventions.md, "State"; ADR-0006).
import { QueryClient } from "@tanstack/react-query";

/** No automatic retry: an error is shown with its reference, and a lost connection is retried by
 * the connection watcher, which refreshes everything once the server answers (#85, decision 9). */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: 30_000, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  });
}
