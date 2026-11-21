// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://datalab.test/"}
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, call, csrfToken, setRequestLanguage } from "../src/data/api.js";
import { isOnline } from "../src/data/connection.js";
import { connectEvents, eventsAddress } from "../src/data/events.js";
import { ApiError, isNotFound, NetworkError, problemOf } from "../src/data/problem.js";
import { sessionState, setSession, signInAddress } from "../src/data/session.js";
import { PROBE_INTERVAL_MS, watchConnection } from "../src/data/watch.js";
import { FakeEventSource, json, problem, profile, REFERENCE, serve, setUp } from "./harness.js";

beforeEach(setUp);
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("problems", () => {
  it("reads the problem JSON defensively and keeps only a well-formed reference [NFR-REL-007]", () => {
    expect(
      problemOf(422, {
        code: "expression_invalid",
        title: "Not valid",
        detail: "Fix it",
        reference: REFERENCE,
      }),
    ).toEqual({
      status: 422,
      code: "expression_invalid",
      title: "Not valid",
      detail: "Fix it",
      reference: REFERENCE,
    });
    expect(problemOf(502, "<html>Bad gateway</html>")).toEqual({ status: 502, code: "unknown" });
    expect(problemOf(500, { reference: "not-a-reference" })).toEqual({
      status: 500,
      code: "unknown",
    });
  });

  it("treats an object the user may not read as not found, but not a refused action [NFR-REL-007]", () => {
    expect(isNotFound(new ApiError({ status: 404, code: "not_found" }))).toBe(true);
    expect(isNotFound(new ApiError({ status: 403, code: "permission_denied" }))).toBe(true);
    expect(isNotFound(new ApiError({ status: 403, code: "reauthentication_required" }))).toBe(
      false,
    );
    expect(isNotFound(new NetworkError())).toBe(false);
  });
});

describe("requests", () => {
  it("returns the data of a success and sends the language and the forgery token [NFR-USE-004]", async () => {
    const stub = serve({ "PATCH /api/v1/me": () => json(profile()) });
    setRequestLanguage("fr");
    const found = await call(() => api.PATCH("/api/v1/me", { body: { language: "fr" } }));
    expect(found.display_name).toBe("Amina Moreau");
    const request = stub.requests.at(0);
    expect(request?.headers.get("Accept-Language")).toBe("fr");
    expect(csrfToken()).toBe("forgery-token");
    expect(request?.headers.get("X-DL-CSRF")).toBe("forgery-token");
  });

  it("ends the session on 401 and asks for a recent sign-in on reauthentication_required [NFR-REL-007]", async () => {
    serve({
      "POST /api/v1/me/tokens": () => problem(403, "reauthentication_required"),
      "GET /api/v1/me": () => problem(401, "not_authenticated"),
    });
    await expect(
      call(() =>
        api.POST("/api/v1/me/tokens", {
          body: { name: "ci", scopes: ["read"], expires_at: "2027-01-01T00:00:00Z" },
        }),
      ),
    ).rejects.toBeInstanceOf(ApiError);
    expect(sessionState()).toBe("reauthenticate");
    const error: unknown = await call(() => api.GET("/api/v1/me")).catch(
      (caught: unknown) => caught,
    );
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).problem).toMatchObject({ status: 401, reference: REFERENCE });
    expect(sessionState()).toBe("ended");
  });

  it("goes offline without an answer, and recovers by itself once the server answers [NFR-REL-007]", async () => {
    vi.useFakeTimers();
    const stub = serve({ "GET /api/v1/me": () => json(profile()) });
    stub.fetch.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const recovered = vi.fn();
    const stop = watchConnection(recovered);
    await expect(call(() => api.GET("/api/v1/me"))).rejects.toBeInstanceOf(NetworkError);
    expect(isOnline()).toBe(false);
    stub.fetch.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await vi.advanceTimersByTimeAsync(PROBE_INTERVAL_MS);
    expect(isOnline()).toBe(false);
    expect(recovered).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(PROBE_INTERVAL_MS);
    expect(isOnline()).toBe(true);
    expect(recovered).toHaveBeenCalledTimes(1);
    const probes = stub.fetch.mock.calls.length;
    await vi.advanceTimersByTimeAsync(PROBE_INTERVAL_MS * 3);
    expect(stub.fetch.mock.calls.length).toBe(probes);
    stop();
  });

  it("goes offline when the browser says so [NFR-REL-007]", () => {
    serve({});
    const stop = watchConnection(vi.fn());
    window.dispatchEvent(new Event("offline"));
    expect(isOnline()).toBe(false);
    stop();
  });

  it("tries again at once when the browser says it is online [NFR-REL-007]", async () => {
    const stub = serve({ "GET /api/v1/me": () => json(profile()) });
    stub.fetch.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const recovered = vi.fn();
    const stop = watchConnection(recovered);
    await call(() => api.GET("/api/v1/me")).catch(() => undefined);
    window.dispatchEvent(new Event("online"));
    await vi.waitFor(() => {
      expect(recovered).toHaveBeenCalled();
    });
    stop();
  });

  it("signs in through the API and comes back to the given path [FR-NAV-005]", () => {
    expect(signInAddress("/w/abc?tab=2")).toBe("/api/v1/auth/start?return_to=%2Fw%2Fabc%3Ftab%3D2");
  });
});

describe("server events", () => {
  it("states what the tab watches with repeated parameters", () => {
    expect(eventsAddress({})).toBe("/api/v1/events");
    expect(eventsAddress({ workspace_id: ["a", "b"], job_id: ["j"] })).toBe(
      "/api/v1/events?workspace_id=a&workspace_id=b&job_id=j",
    );
  });

  it("passes events to their handlers, ends the session on session.ended, and closes for good when refused", () => {
    const changed = vi.fn();
    const close = connectEvents({}, { "permission.changed": changed });
    const source = FakeEventSource.last;
    expect(source?.url).toBe("/api/v1/events");
    source?.emit("permission.changed", JSON.stringify({ object_id: "x" }));
    expect(changed).toHaveBeenCalledWith({ object_id: "x" });
    source?.emit("permission.changed", "not json");
    expect(changed).toHaveBeenCalledTimes(1);
    source?.emit("session.ended", JSON.stringify({ reason: "revoked" }));
    expect(sessionState()).toBe("ended");
    if (source !== null) {
      source.readyState = FakeEventSource.CLOSED;
      source.emit("error", "");
    }
    expect(source?.closed).toBe(true);
    close();
  });

  it("still signs out when the sign-out's own session.ended arrived first, and stays signed out", () => {
    connectEvents({}, {});
    FakeEventSource.last?.emit("session.ended", JSON.stringify({ reason: "signed_out" }));
    expect(sessionState()).toBe("ended");
    setSession("signedOut");
    expect(sessionState()).toBe("signedOut");
    setSession("ended");
    setSession("active");
    expect(sessionState()).toBe("signedOut");
  });
});
