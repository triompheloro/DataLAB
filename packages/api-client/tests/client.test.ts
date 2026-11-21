// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, it } from "vitest";

import { createClient } from "../src/index";

function recording() {
  const seen: Request[] = [];
  const fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    const request = new Request(input, init);
    seen.push(request);
    return Promise.resolve(
      new Response(JSON.stringify({ items: [] }), {
        headers: { "Content-Type": "application/json" },
      }),
    );
  };
  const at = (index: number): Request => {
    const request = seen.at(index);
    if (request === undefined) throw new Error(`no request ${String(index)}`);
    return request;
  };
  return { at, fetch };
}

it("calls an operation by its path, typed from the OpenAPI file", async () => {
  const { at, fetch } = recording();
  const client = createClient({ fetch });
  const { data } = await client.GET("/api/v1/workspaces", { baseUrl: "http://localhost" });
  expect(data?.items).toEqual([]);
  expect(new URL(at(0).url).pathname).toBe("/api/v1/workspaces");
  expect(at(0).headers.has("X-DL-CSRF")).toBe(false);
});

it("sends the request forgery token on a state-changing request only [T-NET-03]", async () => {
  const { at, fetch } = recording();
  const client = createClient({ fetch, csrfToken: () => "forgery-token" });
  await client.GET("/api/v1/workspaces", { baseUrl: "http://localhost" });
  await client.POST("/api/v1/workspaces", {
    baseUrl: "http://localhost",
    body: { name: "Sales" },
  });
  expect(at(0).headers.has("X-DL-CSRF")).toBe(false);
  expect(at(1).headers.get("X-DL-CSRF")).toBe("forgery-token");
});

it("asks for errors in the interface language [NFR-USE-004]", async () => {
  const { at, fetch } = recording();
  const client = createClient({ fetch, language: () => "fr" });
  await client.GET("/api/v1/workspaces", { baseUrl: "http://localhost" });
  expect(at(0).headers.get("Accept-Language")).toBe("fr");
});
