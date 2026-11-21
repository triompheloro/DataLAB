// SPDX-License-Identifier: AGPL-3.0-or-later
// The entry point of the web application (ADR-0006).
import "@datalab/ui/base.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter } from "react-router";

import { createQueryClient } from "./data/query.js";
import { App, appRoutes } from "./shell/App.js";

const root = document.getElementById("root");
if (root !== null) {
  createRoot(root).render(
    <StrictMode>
      <App client={createQueryClient()} router={createBrowserRouter(appRoutes())} />
    </StrictMode>,
  );
}
