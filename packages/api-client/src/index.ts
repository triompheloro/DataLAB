// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The DataLab API client, typed from the generated OpenAPI file (repository.md, "Contracts").
 * Paths are relative: requests go to the page's own origin.
 */
import createFetchClient from "openapi-fetch";

import type { paths } from "./schema";

export type { components, paths } from "./schema";

export interface ClientOptions {
  /** The request forgery token of the session, sent on state-changing requests. */
  csrfToken?: () => string | undefined;
  /** The interface language: error titles and details come back in it (conventions.md, "Errors"). */
  language?: () => string | undefined;
  /** The origin requests go to; by default paths stay relative to the page. */
  baseUrl?: string;
  /** For tests: the fetch to use. */
  fetch?: typeof globalThis.fetch;
}

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

export function createClient(options: ClientOptions = {}) {
  const client = createFetchClient<paths>({
    baseUrl: options.baseUrl ?? "",
    credentials: "same-origin",
    ...(options.fetch ? { fetch: options.fetch } : {}),
  });
  client.use({
    onRequest({ request }) {
      const token = options.csrfToken?.();
      if (token !== undefined && !SAFE_METHODS.has(request.method)) {
        request.headers.set("X-DL-CSRF", token);
      }
      const language = options.language?.();
      if (language !== undefined) {
        request.headers.set("Accept-Language", language);
      }
      return request;
    },
  });
  return client;
}
