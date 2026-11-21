// SPDX-License-Identifier: AGPL-3.0-or-later
// Errors of the API as the screens see them (conventions.md, "Errors"; NFR-REL-007; #85,
// decisions 8 and 9).

/** An answer of the API that is not a success: its problem JSON, read defensively. */
export interface Problem {
  status: number;
  /** The stable identifier the interface branches on; "unknown" when the answer had none. */
  code: string;
  /** The translated title and detail, when the answer gave them. */
  title?: string;
  detail?: string;
  /** The correlation id of the request, shown to the user to quote. */
  reference?: string;
}

const REFERENCE = /^[0-9a-f]{32}$/u;

/** An answer of the API with an error status. */
export class ApiError extends Error {
  constructor(readonly problem: Problem) {
    super(problem.code);
    this.name = "ApiError";
  }
}

/** No answer at all: the network, or the server, cannot be reached. */
export class NetworkError extends Error {
  constructor() {
    super("network");
    this.name = "NetworkError";
  }
}

function text(value: unknown): string | undefined {
  return typeof value === "string" && value !== "" ? value : undefined;
}

/** The problem of an error answer, from its status and its body (parsed JSON, text or nothing). */
export function problemOf(status: number, body: unknown): Problem {
  const fields =
    typeof body === "object" && body !== null
      ? new Map(Object.entries(body))
      : new Map<string, unknown>();
  const reference = text(fields.get("reference"));
  const problem: Problem = { status, code: text(fields.get("code")) ?? "unknown" };
  const title = text(fields.get("title"));
  const detail = text(fields.get("detail"));
  if (title !== undefined) {
    problem.title = title;
  }
  if (detail !== undefined) {
    problem.detail = detail;
  }
  if (reference !== undefined && REFERENCE.test(reference)) {
    problem.reference = reference;
  }
  return problem;
}

/** An object the user may not see looks the same as one that does not exist (#85, decision 8). */
export function isNotFound(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.problem.status === 404 ||
      (error.problem.status === 403 && error.problem.code === "permission_denied"))
  );
}
