import assert from "node:assert/strict";
import { after, before, beforeEach, describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { FakeBackend } from "../../fake-backend/server.ts";
import type { ApiClient, JobEvent, RunImage } from "../../lib/api.ts";
import { createApiClient } from "../../lib/api.ts";
import { followJob } from "../../lib/events.ts";
import type { GalleryState } from "../../lib/gallery.ts";
import {
  applyJobEvent,
  newGallery,
  progressFraction,
  progressText,
} from "../../lib/gallery.ts";
import { Gallery } from "../../components/Gallery.tsx";
import { BODY, configure, release, wait, waitFor } from "./helpers.ts";

function image(id: string, score: number): RunImage {
  return { id, score, url: `/api/runs/r/images/${id}/file` } as RunImage;
}

function play(events: JobEvent[], start = newGallery()): GalleryState {
  return events.reduce(applyJobEvent, start);
}

function ready(id: string, score: number): JobEvent {
  return { type: "image_ready", image: image(id, score) };
}

function ids(gallery: GalleryState): string[] {
  return gallery.images.map((found) => found.id);
}

function scores(gallery: GalleryState): number[] {
  return gallery.images.map((found) => found.score);
}

describe("gallery state", () => {
  it("starts empty, running and without a total", () => {
    const gallery = newGallery();
    assert.equal(gallery.phase, "running");
    assert.equal(gallery.total, null);
    assert.deepEqual(gallery.images, []);
  });

  it("keeps the best score first after every image", () => {
    let gallery = newGallery();
    const expected = [["a"], ["b", "a"], ["b", "a", "c"], ["d", "b", "a", "c"]];
    [ready("a", 50), ready("b", 83), ready("c", 25), ready("d", 100)].forEach((event, index) => {
      gallery = applyJobEvent(gallery, event);
      assert.deepEqual(ids(gallery), expected[index]);
    });
  });

  it("breaks a tie by id, as the backend does", () => {
    const gallery = play([ready("002", 70), ready("000", 70), ready("001", 70)]);
    assert.deepEqual(ids(gallery), ["000", "001", "002"]);
  });

  it("does not change the previous state", () => {
    const first = play([ready("a", 10)]);
    const images = first.images;
    applyJobEvent(first, ready("b", 90));
    assert.equal(first.images, images);
    assert.deepEqual(ids(first), ["a"]);
  });

  for (const [event, phase] of [
    [{ type: "job_done" }, "done"],
    [{ type: "job_cancelled" }, "cancelled"],
    [{ type: "job_error", message: "out of memory" }, "failed"],
  ] as [JobEvent, GalleryState["phase"]][]) {
    it(`keeps the images on ${event.type}`, () => {
      const gallery = play([ready("a", 40), ready("b", 60), event]);
      assert.equal(gallery.phase, phase);
      assert.deepEqual(ids(gallery), ["b", "a"]);
    });
  }

  it("measures progress over the whole job", () => {
    let gallery = play([{ type: "job_started", total: 4 }]);
    assert.equal(progressFraction(gallery), 0);
    gallery = applyJobEvent(gallery, {
      type: "progress",
      image_index: 1,
      step: 5,
      total_steps: 10,
    });
    assert.equal(progressFraction(gallery), 1.5 / 4);
    gallery = applyJobEvent(gallery, {
      type: "progress",
      image_index: 3,
      step: 10,
      total_steps: 10,
    });
    assert.equal(progressFraction(gallery), 1);
  });

  it("describes each moment of a job", () => {
    let gallery = newGallery();
    assert.equal(progressText(gallery), "Waiting for the GPU…");
    gallery = applyJobEvent(gallery, { type: "job_started", total: 3 });
    assert.equal(progressText(gallery), "Starting…");
    gallery = applyJobEvent(gallery, {
      type: "progress",
      image_index: 1,
      step: 2,
      total_steps: 30,
    });
    gallery = applyJobEvent(gallery, ready("a", 10));
    assert.equal(progressText(gallery), "Image 2 of 3, step 2 of 30. 1 of 3 ready.");
  });

  it("says how a job ended and what is kept", () => {
    assert.equal(progressText(play([ready("a", 1), { type: "job_done" }])), "Done: 1 image.");
    assert.equal(
      progressText(play([ready("a", 1), ready("b", 2), { type: "job_cancelled" }])),
      "Cancelled: 2 images kept.",
    );
    assert.equal(progressText(play([{ type: "job_cancelled" }])), "Cancelled.");
    assert.equal(
      progressText(play([ready("a", 1), { type: "job_error", message: "x" }])),
      "Stopped: 1 image kept.",
    );
  });

  it("leaves improved versions out of every count", () => {
    const improved = { ...image("a-improved", 9), improved_from: "a" };
    const shown = (gallery: GalleryState) => ({
      ...gallery,
      images: [...gallery.images, improved],
    });

    assert.equal(
      progressText(shown(play([ready("a", 1), ready("b", 2), { type: "job_done" }]))),
      "Done: 2 images.",
    );
    assert.equal(
      progressText(shown(play([ready("a", 1), { type: "job_cancelled" }]))),
      "Cancelled: 1 image kept.",
    );
    assert.equal(
      progressText(shown(play([ready("a", 1), { type: "job_error", message: "x" }]))),
      "Stopped: 1 image kept.",
    );
    assert.equal(
      progressText(
        shown(
          play([
            { type: "job_started", total: 3 },
            { type: "progress", image_index: 1, step: 2, total_steps: 30 },
            ready("a", 1),
          ]),
        ),
      ),
      "Image 2 of 3, step 2 of 30. 1 of 3 ready.",
    );
  });
});

describe("gallery component", () => {
  function render(gallery: GalleryState): string {
    return renderToStaticMarkup(createElement(Gallery, { gallery, onOpen: () => {} }));
  }

  it("shows the images in the order of the state, each with its score", () => {
    const html = render(play([ready("low", 25), ready("high", 83), ready("mid", 50)]));
    assert.deepEqual(
      [...html.matchAll(/data-image-id="([^"]+)"/g)].map((match) => match[1]),
      ["high", "mid", "low"],
    );
    assert.deepEqual(
      [...html.matchAll(/Score (\d+)/g)].map((match) => match[1]),
      ["83", "50", "25"],
    );
  });

  it("loads each image from the backend", () => {
    const html = render(play([ready("000", 50)]));
    assert.match(html, /<img src="http:\/\/127\.0\.0\.1:8765\/api\/runs\/r\/images\/000\/file"/);
  });

  it("shows a progress bar only while the job runs", () => {
    const running = play([{ type: "job_started", total: 2 }]);
    assert.match(render(running), /<progress/);
    assert.doesNotMatch(render(applyJobEvent(running, { type: "job_done" })), /<progress/);
  });

  it("keeps showing the images after a cancel", () => {
    const html = render(play([ready("a", 40), ready("b", 60), { type: "job_cancelled" }]));
    assert.equal(html.match(/<img /g)?.length, 2);
    assert.match(html, /Cancelled: 2 images kept\./);
  });
});

describe("gallery on the events of the fake backend", () => {
  const backend = new FakeBackend();
  let baseUrl = "";
  let client: ApiClient = createApiClient("http://unused");
  let stop: (() => void) | undefined;

  before(async () => {
    baseUrl = await backend.listen(0);
    client = createApiClient(baseUrl);
  });
  beforeEach(() => configure(baseUrl, { hold: true, successfulReads: [12, 20, 6, 24] }));
  after(async () => {
    await backend.close();
  });

  /** Start a held job and return a getter of the gallery it builds, as Studio does. */
  async function follow(count: number): Promise<{ jobId: string; gallery: () => GalleryState }> {
    const { job_id } = await client.startJob({ ...BODY, count });
    let gallery = newGallery();
    stop?.();
    stop = followJob(
      job_id,
      {
        onEvent: (event) => {
          gallery = applyJobEvent(gallery, event);
        },
      },
      client,
    );
    return { jobId: job_id, gallery: () => gallery };
  }

  it("shows images one at a time, in order, before the end of the job", async () => {
    const { gallery } = await follow(4);
    // Scores of 12, 20, 6 then 24 reads out of 24.
    const expected = [[50], [83, 50], [83, 50, 25], [100, 83, 50, 25]];

    for (const [index, wanted] of expected.entries()) {
      await release(baseUrl, "image_ready");
      await waitFor(() => gallery().images.length === index + 1);
      // Nothing more arrives until the next image is released.
      await wait(30);
      assert.deepEqual(scores(gallery()), wanted);
      assert.equal(gallery().phase, "running");
    }

    await release(baseUrl);
    await waitFor(() => gallery().phase === "done");
    assert.deepEqual(scores(gallery()), [100, 83, 50, 25]);
  });

  it("reports progress before the first image", async () => {
    const { gallery } = await follow(2);
    await release(baseUrl, "progress");
    await waitFor(() => gallery().progress !== null);
    assert.equal(gallery().total, 2);
    assert.deepEqual(gallery().images, []);
    assert.ok(progressFraction(gallery()) > 0);
  });

  it("keeps the images already shown when the job is cancelled", async () => {
    const { jobId, gallery } = await follow(4);
    await release(baseUrl, "image_ready");
    await waitFor(() => gallery().images.length === 1);
    await release(baseUrl, "image_ready");
    await waitFor(() => gallery().images.length === 2);
    assert.deepEqual(scores(gallery()), [83, 50]);

    assert.deepEqual(await client.cancelJob(jobId), { cancelled: true });
    await waitFor(() => gallery().phase === "cancelled");

    assert.deepEqual(scores(gallery()), [83, 50]);
    assert.equal(progressText(gallery()), "Cancelled: 2 images kept.");
  });
});
