import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { after, before, beforeEach, describe, it } from "node:test";

import type { JobEvent, SetupEvent } from "../../lib/api.ts";
import { createApiClient } from "../../lib/api.ts";
import { followEvents, followJob, followSetup } from "../../lib/events.ts";
import { FakeBackend } from "../../fake-backend/server.ts";
import { BODY, collectJob, configure, release, types, wait, waitFor } from "./helpers.ts";

describe("event helper", () => {
  const backend = new FakeBackend();
  let baseUrl = "";
  let client = createApiClient("http://unused");

  before(async () => {
    baseUrl = await backend.listen(0);
    client = createApiClient(baseUrl);
  });
  beforeEach(() => configure(baseUrl));
  after(() => backend.close());

  it("delivers the events of a job in order and ends on the last one", async () => {
    const { job_id } = await client.startJob({ ...BODY, count: 2 });
    const events = await collectJob(client, job_id);
    assert.deepEqual(types(events), [
      "job_started",
      "progress",
      "progress",
      "progress",
      "image_ready",
      "progress",
      "image_ready",
      "job_done",
    ]);
  });

  it("does not reconnect after the last event", async () => {
    const { job_id } = await client.startJob({ ...BODY, count: 1 });
    await collectJob(client, job_id);

    let errors = 0;
    const events: JobEvent[] = [];
    followJob(
      job_id,
      {
        onEvent: (event) => events.push(event),
        onConnectionError: () => {
          errors += 1;
        },
      },
      client,
    );
    await waitFor(() => events.at(-1)?.type === "job_done");
    await wait(100);
    assert.equal(errors, 0);
    assert.equal(events.length, 5);
  });

  it("skips what was already delivered when the connection comes back", async () => {
    await configure(baseUrl, { hold: true });
    const { job_id } = await client.startJob({ ...BODY, count: 2 });
    const events: JobEvent[] = [];
    let retried = false;
    const stop = followJob(
      job_id,
      {
        onEvent: (event) => events.push(event),
        onConnectionError: (retrying) => {
          retried = retrying;
        },
      },
      client,
    );
    await release(baseUrl, "image_ready");
    await waitFor(() => events.some((event) => event.type === "image_ready"));
    const before = events.length;

    await fetch(`${baseUrl}/__fake/drop`, { method: "POST" });
    await waitFor(() => retried);
    await wait(3200); // EventSource waits about 3 s before reconnecting.
    assert.equal(events.length, before);

    await release(baseUrl);
    await waitFor(() => events.at(-1)?.type === "job_done");
    stop();
    assert.deepEqual(types(events), [
      "job_started",
      "progress",
      "progress",
      "progress",
      "image_ready",
      "progress",
      "image_ready",
      "job_done",
    ]);
  });

  it("delivers a last event sent on a new, shorter stream", async () => {
    let connections = 0;
    const server = createServer((_, response) => {
      connections += 1;
      response.writeHead(200, { "content-type": "text/event-stream" });
      const send = (event: SetupEvent) => response.write(`data: ${JSON.stringify(event)}\n\n`);
      if (connections === 1) {
        send({ type: "download_progress", downloaded_bytes: 1, total_bytes: 4 });
        send({ type: "download_progress", downloaded_bytes: 2, total_bytes: 4 });
        setTimeout(() => response.destroy(), 20);
      } else {
        send({ type: "job_done" });
        response.end();
      }
    });
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
    const { port } = server.address() as AddressInfo;

    const events: SetupEvent[] = [];
    followEvents<SetupEvent>(`http://127.0.0.1:${port}/`, { onEvent: (event) => events.push(event) });
    await waitFor(() => events.at(-1)?.type === "job_done");
    server.close();
    server.closeAllConnections();

    assert.equal(connections, 2);
    assert.deepEqual(types(events), ["download_progress", "download_progress", "job_done"]);
  });

  it("stops delivering once stopped", async () => {
    await configure(baseUrl, { hold: true });
    const { job_id } = await client.startJob({ ...BODY, count: 1 });
    const events: JobEvent[] = [];
    const stop = followJob(job_id, { onEvent: (event) => events.push(event) }, client);
    await release(baseUrl, "job_started");
    await waitFor(() => events.length === 1);
    stop();
    await release(baseUrl);
    await wait(100);
    assert.equal(events.length, 1);
  });

  it("reports an unknown job as a connection that will not come back", async () => {
    const retrying = await new Promise<boolean>((resolve) => {
      followJob("unknown", { onEvent: () => {}, onConnectionError: resolve }, client);
    });
    assert.equal(retrying, false);
  });

  it("follows the model download", async () => {
    await configure(baseUrl, { modelsReady: false });
    const events: SetupEvent[] = [];
    followSetup({ onEvent: (event) => events.push(event) }, client);
    await waitFor(() => events.at(-1)?.type === "job_done");
    assert.deepEqual(types(events), [
      "download_progress",
      "download_progress",
      "download_progress",
      "job_done",
    ]);
    assert.equal((await client.getSystem()).models_ready, true);
  });
});
