// SPDX-License-Identifier: AGPL-3.0-or-later
import { useRouteError } from "react-router";

import { isNotFound } from "../../data/problem.js";
import { ErrorState } from "./ErrorState.js";
import { NotFound } from "./NotFound.js";

/** A screen that failed to show: not found when the API says so, otherwise the error itself. */
export function RouteError() {
  const error = useRouteError();
  return isNotFound(error) ? <NotFound /> : <ErrorState error={error} />;
}
