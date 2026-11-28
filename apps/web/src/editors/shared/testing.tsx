// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared set-up of the editor frame's tests: the frame in jsdom with the providers the shell
// gives it.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";

import type { Person, Status } from "../../doc/index.js";
import { I18nProvider } from "../../i18n/I18nProvider.js";
import type { EditorFrameProps } from "./EditorFrame.js";
import type { EditorObject } from "./useObject.js";

export const WORKSPACE = {
  id: "00000000-0000-4000-8000-000000000002",
  name: "Sales team",
  personal: false,
};

export function object(change: Partial<EditorObject> = {}): EditorObject {
  return {
    id: "00000000-0000-4000-8000-00000000c001",
    name: "Quarterly plan",
    type: "sheet",
    workspace_id: WORKSPACE.id,
    folder_id: null,
    description: "",
    tags: [],
    owner_id: "00000000-0000-4000-8000-0000000000aa",
    etag: 'W/"1"',
    my_permission: "manage",
    ...change,
  } as EditorObject;
}

export const SETTLED: Status = {
  connection: "connected",
  access: "write",
  readOnly: false,
  permissionLost: false,
  saved: true,
  reason: null,
  discarded: null,
  storageFailed: false,
  epoch: 0,
};

export function person(userId: string, name: string | undefined, color = "presence-1"): Person {
  return { userId, name, color, selection: undefined, editing: undefined, view: undefined };
}

export function frameProps(
  change: Partial<EditorFrameProps> = {},
): Omit<EditorFrameProps, "children"> {
  return {
    object: object(),
    workspace: WORKSPACE,
    store: null,
    status: SETTLED,
    people: [],
    ...change,
  };
}

/** `ui` in the providers of the shell, signed in nowhere: the data client is the test's. */
export function renderIn(ui: ReactNode, language: "en" | "fr" = "en") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <I18nProvider language={language} region={language === "fr" ? "fr-FR" : "en-GB"}>
        <MemoryRouter>{ui}</MemoryRouter>
      </I18nProvider>
    </QueryClientProvider>,
  );
}
