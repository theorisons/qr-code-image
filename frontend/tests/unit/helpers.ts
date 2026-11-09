import type { ApiClient, JobEvent } from "../../lib/api.ts";
import { followJob } from "../../lib/events.ts";
import type { FakeOptions } from "../../fake-backend/server.ts";

export const BODY = {
  content: "https://example.com",
  prompt: "a quiet forest",
  count: 3,
  advanced: { steps: 2 },
};

export async function configure(baseUrl: string, options: Partial<FakeOptions> = {}): Promise<void> {
  const response = await fetch(`${baseUrl}/__fake/reset`, {
    method: "POST",
    body: JSON.stringify(options),
  });
  if (!response.ok) throw new Error(`reset failed: ${response.status}`);
}

export async function release(baseUrl: string, until?: string): Promise<number> {
  const response = await fetch(`${baseUrl}/__fake/release`, {
    method: "POST",
    body: JSON.stringify(until ? { until } : {}),
  });
  const { released } = (await response.json()) as { released: number };
  return released;
}

export function wait(milliseconds: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

export async function waitFor(check: () => boolean, timeout = 8000): Promise<void> {
  const deadline = Date.now() + timeout;
  while (!check()) {
    if (Date.now() > deadline) throw new Error("timed out waiting for a condition");
    await wait(5);
  }
}

const LAST = ["job_done", "job_cancelled", "job_error"];

/** Follow a job with the real helper, and return every event once its last one arrives. */
export function collectJob(client: ApiClient, jobId: string): Promise<JobEvent[]> {
  return new Promise((resolve, reject) => {
    const events: JobEvent[] = [];
    followJob(
      jobId,
      {
        onEvent: (event) => {
          events.push(event);
          if (LAST.includes(event.type)) resolve(events);
        },
        onConnectionError: (retrying) => {
          if (!retrying) reject(new Error("the event stream closed"));
        },
      },
      client,
    );
  });
}

export function types(events: { type: string }[]): string[] {
  return events.map((event) => event.type);
}
