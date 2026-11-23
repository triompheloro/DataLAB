// SPDX-License-Identifier: AGPL-3.0-or-later
// The shell in jsdom against a stub API: requests are answered by handlers and recorded.
import { render } from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { vi } from "vitest";

import { markOnline } from "../src/data/connection.js";
import type { Profile } from "../src/data/profile.js";
import { createQueryClient } from "../src/data/query.js";
import { resetSession } from "../src/data/session.js";
import { App, appRoutes } from "../src/shell/App.js";

export const PERSONAL = "00000000-0000-4000-8000-000000000001";
export const SALES = "00000000-0000-4000-8000-000000000002";
export const REFERENCE = "4bf92f3577b34da6a3ce929d0e0e4736";

export function profile(change: Partial<Profile> = {}): Profile {
  return {
    id: "00000000-0000-4000-8000-0000000000aa",
    email: "amina@example.test",
    display_name: "Amina Moreau",
    is_platform_admin: false,
    may_create_workspaces: false,
    preferences: {},
    workspaces: [
      { id: PERSONAL, name: "Amina Moreau", is_personal: true, role: "administrator" },
      { id: SALES, name: "Sales team", is_personal: false, role: "editor" },
    ],
    ...change,
  };
}

export type Handler = (request: Request) => Response | Promise<Response>;

export function json(body: unknown, status = 200, type = "application/json"): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });
}

export function problem(status: number, code: string, extra: object = {}): Response {
  return json(
    { type: "https://datalab.invalid/errors/x", status, code, reference: REFERENCE, ...extra },
    status,
    "application/problem+json",
  );
}

/** Answer requests by "METHOD /path"; anything else is a 404 problem. */
export function serve(handlers: Record<string, Handler>) {
  const requests: Request[] = [];
  const found = new Map(Object.entries(handlers));
  const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const request = new Request(input, init);
    requests.push(request.clone());
    const handler = found.get(`${request.method} ${new URL(request.url).pathname}`);
    return Promise.resolve(handler === undefined ? problem(404, "not_found") : handler(request));
  });
  vi.stubGlobal("fetch", fetch);
  return { requests, fetch, set: (key: string, handler: Handler) => found.set(key, handler) };
}

/** A media query list that answers `narrow` for every query. */
export function viewport(narrow: boolean): void {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: narrow,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
}

/** A stand-in for the browser's event stream, driven by the test. */
export class FakeEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  static last: FakeEventSource | null = null;
  readyState = FakeEventSource.OPEN;
  readonly listeners = new Map<string, ((event: MessageEvent<string>) => void)[]>();
  closed = false;
  constructor(readonly url: string) {
    FakeEventSource.last = this;
  }
  addEventListener(name: string, listener: (event: MessageEvent<string>) => void): void {
    this.listeners.set(name, [...(this.listeners.get(name) ?? []), listener]);
  }
  close(): void {
    this.closed = true;
    this.readyState = FakeEventSource.CLOSED;
  }
  emit(name: string, data: string): void {
    for (const listener of this.listeners.get(name) ?? []) {
      listener(new MessageEvent(name, { data }));
    }
  }
}

export function setUp(): void {
  viewport(false);
  vi.stubGlobal("EventSource", FakeEventSource);
  FakeEventSource.last = null;
  resetSession();
  markOnline();
  document.cookie = "__Host-dl_csrf=forgery-token; Secure; Path=/";
  delete document.documentElement.dataset.theme;
  delete document.documentElement.dataset.density;
  try {
    window.localStorage.clear();
  } catch {
    // No storage in this environment.
  }
}

/** The application at `path`, the page's own address set to it too. */
export function renderApp(path: string, options: { pseudoLocale?: boolean } = {}) {
  window.history.replaceState(null, "", path);
  const client = createQueryClient();
  const router = createMemoryRouter(appRoutes(options), { initialEntries: [path] });
  const view = render(<App client={client} router={router} />);
  return { ...view, router, client };
}
