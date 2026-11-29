// SPDX-License-Identifier: AGPL-3.0-or-later
// The addresses of the application (information-architecture.md, "URL scheme"; FR-NAV-005).
// Each names a screen; a screen is plugged in by its work package through `SCREENS`. An address
// outside the scheme, a workspace the user is not a member of, and a screen not built yet all
// show the same "not found" page (#85, decision 8).
import { type ComponentType, lazy, Suspense } from "react";
import { Outlet, type RouteObject, useParams } from "react-router";

import { useProfile } from "../data/profile.js";
import type { ShareProps } from "../editors/shared/services.js";
import { NotFound } from "./states/NotFound.js";
import { RouteError } from "./states/RouteError.js";

export type ScreenId =
  | "home"
  | "search"
  | "workspace"
  | "folder"
  | "connection"
  | "workspaceSettings"
  | "dataset"
  | "recipe"
  | "model"
  | "sheet"
  | "dashboard"
  | "dashboardEditor"
  | "notebook"
  | "notebookReport"
  | "experiment"
  | "run"
  | "runComparison"
  | "registeredModel"
  | "jobs"
  | "administration"
  | "userSettings";

/** The screens built so far, by the work packages that build them. */
export const SCREENS = new Map<ScreenId, ComponentType>();

// The test-only `scratch` document editor stands for the sheet screen in test builds. The
// build replaces `import.meta.env.VITE_DL_SCRATCH` by a constant (apps/web/vite.config.ts), so
// that any other build drops this import and the editor's chunk with it (WP-M1-39).
if (import.meta.env.VITE_DL_SCRATCH === "on") {
  const Scratch = lazy(async () => {
    const [{ ScratchEditor }, { EditorServicesContext }, { ShareDialog }, { asItem }] =
      await Promise.all([
        import("../editors/shared/scratch/ScratchEditor.js"),
        import("../editors/shared/services.js"),
        import("./sharing/ShareDialog.js"),
        import("./browser/catalogue.js"),
      ]);
    // What the frame uses from the shell: the Share dialog of an object.
    const services = {
      Share: ({ object, workspace, onClose }: ShareProps) => (
        <ShareDialog item={asItem.object(object)} workspace={workspace} onClose={onClose} />
      ),
    };
    return {
      default: () => (
        <EditorServicesContext.Provider value={services}>
          <ScratchEditor />
        </EditorServicesContext.Provider>
      ),
    };
  });
  SCREENS.set("sheet", () => (
    <Suspense>
      <Scratch />
    </Suspense>
  ));
}

function Screen({ id }: { id: ScreenId }) {
  const Found = SCREENS.get(id);
  return Found === undefined ? <NotFound /> : <Found />;
}

/** The workspace of the address, when the user is a member; otherwise not found. */
function WorkspaceScope() {
  const { workspace } = useParams();
  const profile = useProfile();
  const member = profile.data?.workspaces.some((found) => found.id === workspace) ?? false;
  return member ? <Outlet /> : <NotFound />;
}

const route = (path: string, id: ScreenId): RouteObject => ({ path, element: <Screen id={id} /> });
const each = (base: string, sections: readonly string[], id: ScreenId): RouteObject[] =>
  sections.map((section) => route(`${base}/${section}`, id));

export const WORKSPACE_SETTINGS = ["members", "quotas", "secrets", "bin"] as const;
export const DATASET_TABS = ["overview", "columns", "refreshes", "lineage", "security"] as const;
export const ADMINISTRATION = [
  "users",
  "groups",
  "auth",
  "workspaces",
  "environments",
  "network",
  "audit",
  "health",
] as const;
export const USER_SETTINGS = ["profile", "preferences", "sessions", "tokens", "security"] as const;

export const ROUTES: RouteObject[] = [
  {
    errorElement: <RouteError />,
    children: [
      route("/", "home"),
      route("/search", "search"),
      {
        path: "/w/:workspace",
        element: <WorkspaceScope />,
        children: [
          { index: true, element: <Screen id="workspace" /> },
          route("f/:folder", "folder"),
          route("connections/:id", "connection"),
          ...each("settings", WORKSPACE_SETTINGS, "workspaceSettings"),
          ...each("datasets/:id", DATASET_TABS, "dataset"),
          route("datasets/:id/recipe", "recipe"),
          route("models/:id", "model"),
          route("sheets/:id", "sheet"),
          route("dashboards/:id/:page", "dashboard"),
          route("dashboards/:id/:page/edit", "dashboardEditor"),
          route("notebooks/:id", "notebook"),
          route("notebooks/:id/report", "notebookReport"),
          route("experiments/:id", "experiment"),
          route("experiments/:id/runs/:run", "run"),
          route("experiments/:id/compare", "runComparison"),
          route("registry/:id/v/:version", "registeredModel"),
          { path: "*", element: <NotFound /> },
        ],
      },
      route("/jobs", "jobs"),
      ...each("/admin", ADMINISTRATION, "administration"),
      ...each("/settings", USER_SETTINGS, "userSettings"),
      { path: "*", element: <NotFound /> },
    ],
  },
];
