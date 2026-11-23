// SPDX-License-Identifier: AGPL-3.0-or-later
import { type QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, type RouteObject, RouterProvider } from "react-router";

import "./admin/index.js";
import "./browser/index.js";
import "./settings/index.js";
import "./workspace/index.js";
import "./home/index.js";
import "./search/index.js";

import { ROUTES } from "./routes.js";
import { Shell, type ShellProps } from "./Shell.js";

/** Every address inside the shell. */
export function appRoutes(props: ShellProps = {}): RouteObject[] {
  return [{ element: <Shell {...props} />, children: ROUTES }];
}

export interface AppProps {
  client: QueryClient;
  router: ReturnType<typeof createBrowserRouter>;
}

export function App({ client, router }: AppProps) {
  return (
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}
