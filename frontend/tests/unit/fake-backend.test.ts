import assert from "node:assert/strict";
import { after, before, beforeEach, describe, it } from "node:test";

import type { JobEvent, RunImage } from "../../lib/api.ts";
import { createApiClient } from "../../lib/api.ts";
import { followJob } from "../../lib/events.ts";
import { FakeBackend } from "../../fake-backend/server.ts";
import { BODY, collectJob, configure, release, types, wait, waitFor } from "./helpers.ts";

describe("fake backend", () => {
  const backend = new FakeBackend();
  let baseUrl = "";
  let client = createApiClient("http://unused");

  before(async () => {
    baseUrl = await backend.listen(0);
    client = createApiClient(baseUrl);
  });
  beforeEach(() => configure(baseUrl));
  after(() => backend.close());

  it("listens on this machine only", () => {
    assert.equal(new URL(baseUrl).hostname, "127.0.0.1");
  });

  it("lets a test release images one at a time, and keeps the run sorted", async () => {
    await configure(baseUrl, { hold: true, successfulReads: [6, 24, 12] });
    const { job_id, run_id } = await client.startJob(BODY);
    const events: JobEvent[] = [];
    const stop = followJob(job_id, { onEvent: (event) => events.push(event) }, client);
    const ready = () => events.filter((event) => event.type === "image_ready").length;
    const scores = async () => (await client.getRun(run_id)).images.map((image) => image.score);

    await wait(50);
    assert.equal(events.length, 0);
    assert.deepEqual(await scores(), []);

    await release(baseUrl, "image_ready");
    await waitFor(() => ready() === 1);
    await wait(30);
    assert.equal(ready(), 1);
    assert.deepEqual(await scores(), [25]);

    await release(baseUrl, "image_ready");
    await waitFor(() => ready() === 2);
    assert.deepEqual(await scores(), [100, 25]);

    await release(baseUrl, "image_ready");
    await waitFor(() => ready() === 3);
    assert.deepEqual(await scores(), [100, 50, 25]);
    assert.notEqual(events.at(-1)?.type, "job_done");

    await release(baseUrl);
    await waitFor(() => events.at(-1)?.type === "job_done");
    stop();
  });

  it("starts the next image before the previous one is ready, as the real worker does", async () => {
    const { job_id } = await client.startJob({ ...BODY, count: 2 });
    const events = await collectJob(client, job_id);
    const firstReady = events.findIndex((event) => event.type === "image_ready");
    const previous = events[firstReady - 1];
    assert.equal(previous.type, "progress");
    assert.equal(previous.type === "progress" && previous.image_index, 1);
  });

  it("keeps finished images when a job is cancelled", async () => {
    await configure(baseUrl, { hold: true });
    const { job_id, run_id } = await client.startJob(BODY);
    await release(baseUrl, "image_ready");
    const seen: JobEvent[] = [];
    const stop = followJob(job_id, { onEvent: (event) => seen.push(event) }, client);
    await waitFor(() => seen.some((event) => event.type === "image_ready"));
    stop();

    assert.deepEqual(await client.cancelJob(job_id), { cancelled: true });
    const events = await collectJob(client, job_id);
    assert.equal(events.filter((event) => event.type === "job_cancelled").length, 1);
    assert.equal(events.at(-1)?.type, "job_cancelled");
    assert.equal((await client.getRun(run_id)).images.length, 1);
  });

  it("still delivers an image generated before the cancel", async () => {
    await configure(baseUrl, { hold: true });
    const { job_id, run_id } = await client.startJob({ ...BODY, count: 2 });
    // job_started and the two steps of the first image: it is generated, not yet scored.
    const seen: JobEvent[] = [];
    const stop = followJob(job_id, { onEvent: (event) => seen.push(event) }, client);
    await release(baseUrl, "job_started");
    await release(baseUrl, "progress");
    await release(baseUrl, "progress");
    await waitFor(() => seen.length === 3);
    stop();

    await client.cancelJob(job_id);
    const events = await collectJob(client, job_id);
    assert.deepEqual(types(events), [
      "job_started",
      "progress",
      "progress",
      "image_ready",
      "job_cancelled",
    ]);
    assert.equal((await client.getRun(run_id)).images.length, 1);
  });

  it("runs one job at a time, and a job cancelled while queued sends only job_cancelled", async () => {
    await configure(baseUrl, { hold: true });
    const first = await client.startJob(BODY);
    const second = await client.startJob(BODY);
    await client.cancelJob(second.job_id);
    assert.deepEqual(types(await collectJob(client, second.job_id)), ["job_cancelled"]);

    await release(baseUrl);
    assert.equal((await collectJob(client, first.job_id)).at(-1)?.type, "job_done");
  });

  it("ends a failing job with job_error and keeps its finished images", async () => {
    await configure(baseUrl, { failAfterImages: 1, errorMessage: "Out of memory" });
    const { job_id, run_id } = await client.startJob(BODY);
    const events = await collectJob(client, job_id);
    assert.deepEqual(events.at(-1), { type: "job_error", message: "Out of memory" });
    assert.equal((await client.getRun(run_id)).images.length, 1);
  });

  it("keeps a run without images out of the list, but can read it", async () => {
    await configure(baseUrl, { hold: true });
    const { run_id } = await client.startJob(BODY);
    assert.deepEqual(await client.listRuns(), []);
    assert.deepEqual((await client.getRun(run_id)).images, []);
  });

  it("gives image seeds that follow the first one", async () => {
    const { job_id, run_id } = await client.startJob({
      ...BODY,
      advanced: { steps: 1, seed: 40 },
    });
    await collectJob(client, job_id);
    const images = (await client.getRun(run_id)).images;
    const byId = (id: string) => images.find((image: RunImage) => image.id === id)?.seed;
    assert.deepEqual([byId("000"), byId("001"), byId("002")], [40, 41, 42]);
  });

  it("writes reports that tell a wrong content from a code not found", async () => {
    await configure(baseUrl, { successfulReads: [6] });
    const { job_id, run_id } = await client.startJob({ ...BODY, count: 1 });
    await collectJob(client, job_id);
    const [image] = (await client.getRun(run_id)).images;
    const reads = image.report.conditions.flatMap((condition) => condition.reads);

    assert.equal(image.report.conditions.length, 8);
    assert.equal(reads.length, 24);
    assert.equal(image.report.successful_reads, 6);
    assert.equal(image.score, 25);
    const status = (name: string) => reads.filter((read) => read.status === name);
    assert.equal(status("ok").length, 6);
    assert.ok(status("ok").every((read) => read.decoded === BODY.content));
    assert.ok(status("wrong_content").length > 0);
    assert.ok(status("wrong_content").every((read) => read.decoded && read.decoded !== BODY.content));
    assert.ok(status("not_found").length > 0);
    assert.ok(status("not_found").every((read) => read.decoded === null));
  });

  it("holds a model download until it is released", async () => {
    await configure(baseUrl, { modelsReady: false, hold: true });
    const events: { type: string }[] = [];
    const source = new EventSource(client.setupEventsUrl());
    source.onmessage = (message: MessageEvent<string>) => {
      events.push(JSON.parse(message.data) as { type: string });
    };
    try {
      // The download starts when the stream reaches the backend.
      let released = 0;
      for (let attempt = 0; released === 0 && attempt < 400; attempt += 1) {
        released = await release(baseUrl, "download_progress");
        if (released === 0) await wait(5);
      }
      assert.equal(released, 1);
      await waitFor(() => events.length === 1);
      await wait(30);
      assert.deepEqual(types(events), ["download_progress"]);
      assert.equal((await client.getSystem()).models_ready, false);

      await release(baseUrl);
      await waitFor(() => events.at(-1)?.type === "job_done");
      assert.equal((await client.getSystem()).models_ready, true);
    } finally {
      source.close();
    }
  });

  it("fails a model download once, then succeeds", async () => {
    await configure(baseUrl, { modelsReady: false, setupError: "No network" });
    const follow = () =>
      new Promise<string>((resolve) => {
        const source = new EventSource(client.setupEventsUrl());
        source.onmessage = (message: MessageEvent<string>) => {
          const event = JSON.parse(message.data) as { type: string };
          if (event.type !== "download_progress") {
            source.close();
            resolve(event.type);
          }
        };
      });
    assert.equal(await follow(), "job_error");
    assert.equal(await follow(), "job_done");
  });
});
