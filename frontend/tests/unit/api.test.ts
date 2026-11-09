import assert from "node:assert/strict";
import { after, before, beforeEach, describe, it } from "node:test";

import { ApiError, createApiClient } from "../../lib/api.ts";
import { FakeBackend } from "../../fake-backend/server.ts";
import { BODY, collectJob, configure } from "./helpers.ts";

const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

describe("API client", () => {
  const backend = new FakeBackend();
  let baseUrl = "";
  let client = createApiClient("http://unused");

  before(async () => {
    baseUrl = await backend.listen(0);
    client = createApiClient(baseUrl);
  });
  beforeEach(() => configure(baseUrl));
  after(() => backend.close());

  it("starts a job and reads its run, images sorted by score", async () => {
    const { job_id, run_id } = await client.startJob(BODY);
    assert.match(job_id, /^[0-9a-f]{16}$/);
    assert.match(run_id, /^\d{8}-\d{6}-[0-9a-f]{6}$/);
    await collectJob(client, job_id);

    const run = await client.getRun(run_id);
    assert.equal(run.id, run_id);
    assert.equal(run.content, BODY.content);
    assert.equal(run.parameters.steps, 2);
    assert.deepEqual(
      run.images.map((image) => image.score),
      [83, 50, 25],
    );
    assert.deepEqual(
      run.images.map((image) => image.id),
      ["001", "000", "002"],
    );
  });

  it("lists runs newest first", async () => {
    await configure(baseUrl, {
      runs: [
        { created_at: "2026-01-01T10:00:00.000000", successfulReads: [10], prompt: "older" },
        { created_at: "2026-03-01T10:00:00.000000", successfulReads: [10], prompt: "newest" },
        { created_at: "2026-02-01T10:00:00.000000", successfulReads: [10], prompt: "middle" },
      ],
    });
    assert.deepEqual(
      (await client.listRuns()).map((run) => run.prompt),
      ["newest", "middle", "older"],
    );
  });

  it("reports the status and the detail of a refused request", async () => {
    const cases: [() => Promise<unknown>, number, RegExp][] = [
      [() => client.startJob({ ...BODY, count: 0 }), 400, /between 1 and 20/],
      [() => client.startJob({ ...BODY, prompt: "  " }), 400, /prompt must not be empty/],
      [() => client.getRun("nope"), 400, /invalid run id/],
      [() => client.getRun("20260101-000000-abcdef"), 404, /no such run/],
      [() => client.cancelJob("nope"), 404, /no such job/],
    ];
    for (const [call, status, message] of cases) {
      await assert.rejects(call, (error: unknown) => {
        assert.ok(error instanceof ApiError);
        assert.equal(error.status, status);
        assert.match(error.message, message);
        return true;
      });
    }
  });

  it("reports an unreachable backend with status 0", async () => {
    const closed = new FakeBackend();
    const url = await closed.listen(0);
    await closed.close();
    await assert.rejects(createApiClient(url).getSystem(), (error: unknown) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 0);
      assert.match(error.message, /not reachable/);
      return true;
    });
  });

  it("builds the URLs of an image, and the download holds the same PNG", async () => {
    const { job_id, run_id } = await client.startJob({ ...BODY, count: 1 });
    await collectJob(client, job_id);
    const [image] = (await client.getRun(run_id)).images;

    assert.equal(client.imageUrl(image), `${baseUrl}/api/runs/${run_id}/images/000/file`);
    assert.equal(client.downloadUrl(image), `${client.imageUrl(image)}?download=1`);

    const shown = await fetch(client.imageUrl(image));
    assert.equal(shown.headers.get("content-type"), "image/png");
    assert.equal(shown.headers.get("content-disposition"), null);
    const shownBytes = Buffer.from(await shown.arrayBuffer());
    assert.deepEqual([...shownBytes.subarray(0, 8)], PNG_SIGNATURE);

    const downloaded = await fetch(client.downloadUrl(image));
    assert.equal(
      downloaded.headers.get("content-disposition"),
      `attachment; filename="${run_id}-000.png"`,
    );
    assert.deepEqual(Buffer.from(await downloaded.arrayBuffer()), shownBytes);
  });

  it("improves an image once", async () => {
    const { job_id, run_id } = await client.startJob({ ...BODY, count: 1 });
    await collectJob(client, job_id);

    const improvement = await client.improveImage(run_id, "000");
    const events = await collectJob(client, improvement.job_id);
    assert.equal(events.at(-1)?.type, "job_done");

    const run = await client.getRun(run_id);
    const improved = run.images.find((image) => image.id === "000-improved");
    assert.equal(improved?.improved_from, "000");
    assert.equal(improved?.parameters.improvement?.iterations, 20);
    await assert.rejects(client.improveImage(run_id, "000-improved"), /already an improved/);
  });

  it("reads the system status", async () => {
    await configure(baseUrl, { modelsReady: false });
    const status = await client.getSystem();
    assert.equal(status.models_ready, false);
    assert.equal(status.preset?.precision, "float32");
  });

  it("cancels a job only once", async () => {
    await configure(baseUrl, { hold: true });
    const { job_id } = await client.startJob(BODY);
    assert.deepEqual(await client.cancelJob(job_id), { cancelled: true });
    assert.deepEqual(await client.cancelJob(job_id), { cancelled: false });
  });
});
