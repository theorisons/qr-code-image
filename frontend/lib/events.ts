// Server-sent events from the backend. Each event is one unnamed `data:` line of JSON.

import type { JobEvent, SetupEvent } from "./api.ts";
import { api } from "./api.ts";

const LAST_EVENTS = new Set(["job_done", "job_cancelled", "job_error"]);

export interface FollowHandlers<E> {
  onEvent: (event: E) => void;
  /** The connection failed. `retrying` is false when it will not come back by itself. */
  onConnectionError?: (retrying: boolean) => void;
}

/**
 * Follow a stream until its last event, and return a function that stops following.
 *
 * The backend sends every event from the first on each connection, and EventSource
 * reconnects by itself, so events already delivered are skipped after a reconnection.
 * A last event is never skipped: a finished download is reported on a new, shorter stream.
 */
export function followEvents<E extends { type: string }>(
  url: string,
  handlers: FollowHandlers<E>,
): () => void {
  const source = new EventSource(url);
  let delivered = 0;
  let receivedOnConnection = 0;

  source.onopen = () => {
    receivedOnConnection = 0;
  };

  source.onmessage = (message: MessageEvent<string>) => {
    receivedOnConnection += 1;
    const event = JSON.parse(message.data) as E;
    const isLast = LAST_EVENTS.has(event.type);
    if (receivedOnConnection <= delivered && !isLast) {
      return;
    }
    delivered += 1;
    if (isLast) {
      // Otherwise EventSource would reconnect when the server closes the stream.
      source.close();
    }
    handlers.onEvent(event);
  };

  source.onerror = () => {
    handlers.onConnectionError?.(source.readyState !== EventSource.CLOSED);
  };

  return () => source.close();
}

export function followJob(
  jobId: string,
  handlers: FollowHandlers<JobEvent>,
  client = api,
): () => void {
  return followEvents(client.jobEventsUrl(jobId), handlers);
}

export function followSetup(handlers: FollowHandlers<SetupEvent>, client = api): () => void {
  return followEvents(client.setupEventsUrl(), handlers);
}
