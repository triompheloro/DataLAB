// SPDX-License-Identifier: AGPL-3.0-or-later
// The application's API client (repository.md, "Frontend" rule 3): every request of the
// interface goes through `call`, which maps answers to the states the shell shows (#85,
// decisions 6 and 9).
import { createClient } from "@datalab/api-client";

import { markOffline, markOnline } from "./connection.js";
import { ApiError, NetworkError, problemOf } from "./problem.js";
import { setSession } from "./session.js";

const CSRF_COOKIE = "__Host-dl_csrf";
let language: string | undefined;

/** The session's request forgery token, from its readable cookie. */
export function csrfToken(): string | undefined {
  for (const part of document.cookie.split(";")) {
    const [name, ...value] = part.trim().split("=");
    if (name === CSRF_COOKIE) {
      return decodeURIComponent(value.join("="));
    }
  }
  return undefined;
}

/** The language the API writes its error messages in. */
export function setRequestLanguage(value: string): void {
  language = value;
}

/** The page's own origin; `fetch` is looked up at each request, so that tests can replace it. */
export const api = createClient({
  baseUrl: window.location.origin,
  csrfToken,
  language: () => language,
  fetch: (input, init) => globalThis.fetch(input, init),
});

interface Result<T> {
  data?: T;
  error?: unknown;
  response: Response;
}

/** Run a request of `api`: its data on success; otherwise an `ApiError` with the problem, or a
 * `NetworkError` when nothing answered. A 401 ends the session; a 403
 * `reauthentication_required` asks for a recent sign-in. */
export async function call<T>(request: () => Promise<Result<T>>): Promise<T> {
  let result: Result<T>;
  try {
    result = await request();
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    markOffline();
    throw new NetworkError();
  }
  markOnline();
  const { response } = result;
  if (response.ok) {
    return result.data as T;
  }
  const problem = problemOf(response.status, result.error);
  if (problem.status === 401) {
    setSession("ended");
  } else if (problem.status === 403 && problem.code === "reauthentication_required") {
    setSession("reauthenticate");
  }
  throw new ApiError(problem);
}
