// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
import { afterEach, describe, expect, it, vi } from "vitest";

const { post, get, initialise, validate } = vi.hoisted(() => ({
  post: vi.fn(),
  get: vi.fn(),
  initialise: vi.fn(() => Promise.resolve()),
  validate: vi.fn(() => null),
}));

vi.mock("@datalab/core-wasm", () => ({ initialise, validate }));
vi.mock("../data/api.js", () => ({
  api: { POST: post, GET: get },
  call: async <T>(request: () => Promise<{ data?: T; error?: unknown; response: Response }>) => {
    const result = await request();
    if (!result.response.ok) {
      const { ApiError } = await import("../data/problem.js");
      throw new ApiError({ status: result.response.status, code: "refused" });
    }
    return result.data as T;
  },
}));

import { ApiError } from "../data/problem.js";
import { displayName, documentToken, openDocument } from "./open.js";
import { TokenRefused } from "./store.js";

const answer = (status: number, data?: unknown) =>
  Promise.resolve({ data, response: { ok: status < 400, status } as Response });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("opening a document in the browser", () => {
  it("asks the API for a document token and reads its expiry [FR-COLLAB-006]", async () => {
    post.mockReturnValue(
      answer(200, { token: "t", expires_at: "2026-01-01T00:05:00Z", access: "write" }),
    );
    expect(await documentToken("d1", "write")).toEqual({
      token: "t",
      expiresAt: Date.parse("2026-01-01T00:05:00Z"),
    });
    expect(post).toHaveBeenCalledWith("/api/v1/documents/{document_id}/token", {
      params: { path: { document_id: "d1" } },
      body: { access: "write" },
    });
  });

  it("turns a refused or unknown document into a refused token, and keeps other failures [FR-COLLAB-006]", async () => {
    post.mockReturnValue(answer(403));
    await expect(documentToken("d1", "write")).rejects.toBeInstanceOf(TokenRefused);
    post.mockReturnValue(answer(404));
    await expect(documentToken("d1", "read")).rejects.toBeInstanceOf(TokenRefused);
    post.mockReturnValue(answer(500));
    await expect(documentToken("d1", "read")).rejects.toBeInstanceOf(ApiError);
  });

  it("resolves a name from the directory [FR-COLLAB-004]", async () => {
    get.mockReturnValue(answer(200, { display_name: "Ada" }));
    expect(await displayName("u1")).toBe("Ada");
  });

  it("loads the core once and returns a started store [FR-COLLAB-006]", async () => {
    class Socket {
      onopen = null;
      onmessage = null;
      onclose = null;
      close = vi.fn();
      send = vi.fn();
    }
    vi.stubGlobal("WebSocket", Socket);
    vi.stubGlobal("indexedDB", {
      open: () => {
        throw new Error("blocked");
      },
    });
    post.mockReturnValue(
      answer(200, { token: "t", expires_at: "2099-01-01T00:00:00Z", access: "write" }),
    );
    get.mockReturnValue(answer(200, { id: "u1", display_name: "Ada" }));
    const store = await openDocument("d1", "scratch");
    await openDocument("d2", "scratch", "read");
    expect(get).toHaveBeenCalledWith("/api/v1/me");
    expect(initialise).toHaveBeenCalledTimes(1);
    expect(store.status.storageFailed).toBe(true);
    window.dispatchEvent(new Event("online"));
    store.close();
  });
});
