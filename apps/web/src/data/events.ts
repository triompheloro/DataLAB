// SPDX-License-Identifier: AGPL-3.0-or-later
// The server event stream (realtime.md, "Server events"; #85, decision 7). One stream per tab;
// after a disconnection the browser reconnects by itself and sends `Last-Event-ID`, so the
// server replays what was missed. An answer that is not a stream (the endpoint is missing, or
// refuses) closes it for good: the screens then work without live updates.
import { setSession } from "./session.js";

export const EVENT_NAMES = [
  "notification",
  "job.updated",
  "run.metric",
  "run.updated",
  "dataset.version",
  "document.published",
  "comment.changed",
  "object.changed",
  "permission.changed",
  "session.ended",
  "system",
] as const;

export type EventName = (typeof EVENT_NAMES)[number];

/** What a tab watches, sent as repeated query parameters. */
export interface Watched {
  workspace_id?: readonly string[];
  object_id?: readonly string[];
  job_id?: readonly string[];
}

export type EventHandlers = Partial<Record<EventName, (data: unknown) => void>>;

export function eventsAddress(watched: Watched): string {
  const query = new URLSearchParams();
  for (const [name, values] of Object.entries(watched) as [string, readonly string[]][]) {
    for (const value of values) {
      query.append(name, value);
    }
  }
  const text = query.toString();
  return text === "" ? "/api/v1/events" : `/api/v1/events?${text}`;
}

/** Open the stream; returns the function that closes it. `session.ended` ends the session in the
 * shell whatever the handlers say. */
export function connectEvents(watched: Watched, handlers: EventHandlers): () => void {
  const source = new EventSource(eventsAddress(watched), { withCredentials: true });
  const found = new Map(Object.entries(handlers));
  for (const name of EVENT_NAMES) {
    source.addEventListener(name, (event: MessageEvent<string>) => {
      let data: unknown;
      try {
        data = JSON.parse(event.data) as unknown;
      } catch {
        return;
      }
      if (name === "session.ended") {
        setSession("ended");
      }
      found.get(name)?.(data);
    });
  }
  source.addEventListener("error", () => {
    if (source.readyState === EventSource.CLOSED) {
      source.close();
    }
  });
  return () => {
    source.close();
  };
}
