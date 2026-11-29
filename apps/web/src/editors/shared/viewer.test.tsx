// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
// What a viewer sees of a document (WP-M1-42; FR-COLLAB-010): the published content, read from the
// API, not the draft over the sync service, and none of the editing controls.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";

import { json, problem, profile, serve, SALES } from "../../../tests/harness.js";
import { I18nProvider } from "../../i18n/I18nProvider.js";
import { EditorScreen } from "./EditorScreen.js";
import { object } from "./testing.js";

const OBJECT = object({ my_permission: "view", workspace_id: SALES });
const STAND_IN = { published: "Published content", none: "Not there" };

beforeEach(() => {
  document.cookie = "__Host-dl_csrf=forgery-token; Secure; Path=/";
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function screenOf(routes: Parameters<typeof serve>[0]) {
  const server = serve({
    "GET /api/v1/me": () => json(profile()),
    [`GET /api/v1/objects/${OBJECT.id}`]: () => json(OBJECT),
    ...routes,
  });
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <I18nProvider language="en" region="en-GB">
        <MemoryRouter initialEntries={[`/w/${SALES}/sheets/${OBJECT.id}`]}>
          <Routes>
            <Route
              path="/w/:workspace/sheets/:id"
              element={
                <EditorScreen
                  kind="scratch"
                  renderVersion={(version) => <p>{JSON.stringify(version.content)}</p>}
                >
                  {() => <p>{STAND_IN.none}</p>}
                </EditorScreen>
              }
            />
          </Routes>
        </MemoryRouter>
      </I18nProvider>
    </QueryClientProvider>,
  );
  return server;
}

describe("a viewer", () => {
  it("reads the published content and opens no connection to the sync service [FR-COLLAB-010]", async () => {
    const server = screenOf({
      [`GET /api/v1/documents/${OBJECT.id}/content`]: () => json({ title: STAND_IN.published }),
    });
    expect(await screen.findByText(new RegExp(STAND_IN.published, "u"))).toBeTruthy();
    expect(screen.queryByText(STAND_IN.none)).toBeNull();
    expect(screen.queryByRole("button", { name: "History" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Publish" })).toBeNull();
    expect(screen.getByText("You can read this document but not edit it.")).toBeTruthy();
    expect(server.requests.some((request) => request.url.includes("/token"))).toBe(false);
  });

  it("is told when nothing is published yet [FR-COLLAB-010]", async () => {
    screenOf({ [`GET /api/v1/documents/${OBJECT.id}/content`]: () => problem(404, "not_found") });
    expect(await screen.findByText("This document is not published yet.")).toBeTruthy();
  });
});
