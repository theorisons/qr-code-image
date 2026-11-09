import assert from "node:assert/strict";
import { after, before, beforeEach, describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { FakeBackend } from "../../fake-backend/server.ts";
import type { ApiClient, JobEvent, Run, RunImage, ScoreReport } from "../../lib/api.ts";
import { api, createApiClient } from "../../lib/api.ts";
import { applyJobEvent, newGallery } from "../../lib/gallery.ts";
import type { ImprovementState } from "../../lib/improvement.ts";
import {
  applyImprovementEvent,
  imageVersions,
  improvementFraction,
  improvementText,
  isImproving,
  newImprovement,
  sameImage,
  withImproved,
} from "../../lib/improvement.ts";
import { Gallery } from "../../components/Gallery.tsx";
import { RunList } from "../../components/History.tsx";
import { ImageDetails } from "../../components/ImageDetails.tsx";
import { BODY, collectJob, configure, types } from "./helpers.ts";

const noop = () => {};

const REPORT: ScoreReport = {
  score: 42,
  successful_reads: 10,
  total_reads: 24,
  expected: "https://example.com",
  conditions: [],
};

function image(id: string, score: number, run_id = "r"): RunImage {
  return {
    id,
    run_id,
    score,
    url: `/api/runs/${run_id}/images/${id}/file`,
    report: { ...REPORT, score },
    improved_from: id.endsWith("-improved") ? id.replace("-improved", "") : null,
  } as RunImage;
}

const ORIGINAL = image("000", 42);
const IMPROVED = image("000-improved", 50);

function play(events: JobEvent[], start = newImprovement(ORIGINAL)): ImprovementState {
  return events.reduce(applyImprovementEvent, { ...start, phase: "running" as const });
}

function ids(images: RunImage[]): string[] {
  return images.map((found) => found.id);
}

describe("improvement state", () => {
  it("starts with no progress", () => {
    const state = newImprovement(ORIGINAL);
    assert.equal(state.source, ORIGINAL);
    assert.equal(state.phase, "starting");
    assert.equal(state.progress, null);
    assert.equal(improvementFraction(state), 0);
    assert.equal(improvementText(state), "Starting…");
  });

  it("describes each moment of the job", () => {
    assert.equal(improvementText(play([])), "Waiting for the GPU…");
    assert.equal(improvementText(play([{ type: "job_started", total: 1 }])), "Starting…");
    const state = play([
      { type: "job_started", total: 1 },
      { type: "progress", image_index: 0, step: 5, total_steps: 20 },
    ]);
    assert.equal(improvementText(state), "Step 5 of 20.");
    assert.equal(improvementFraction(state), 0.25);
  });

  it("counts a job as started on its first step, even without job_started", () => {
    const state = play([{ type: "progress", image_index: 0, step: 1, total_steps: 20 }]);
    assert.equal(improvementText(state), "Step 1 of 20.");
  });

  for (const [event, phase, text] of [
    [{ type: "job_done" }, "done", "Improvement finished."],
    [{ type: "job_cancelled" }, "cancelled", "Improvement cancelled. The original image is unchanged."],
    [
      { type: "job_error", message: "out of memory" },
      "failed",
      "Improvement failed. The original image is unchanged.",
    ],
  ] as [JobEvent, ImprovementState["phase"], string][]) {
    it(`ends on ${event.type}`, () => {
      const state = play([event]);
      assert.equal(state.phase, phase);
      assert.equal(improvementText(state), text);
      assert.equal(isImproving(state), false);
    });
  }

  it("keeps the message of an error", () => {
    assert.equal(play([{ type: "job_error", message: "out of memory" }]).message, "out of memory");
  });

  it("stays in cancelling while steps still arrive", () => {
    const state = applyImprovementEvent(
      { ...newImprovement(ORIGINAL), phase: "cancelling" },
      { type: "progress", image_index: 0, step: 2, total_steps: 20 },
    );
    assert.equal(state.phase, "cancelling");
    assert.equal(improvementText(state), "Cancelling…");
  });

  it("is improving until the job has ended", () => {
    assert.equal(isImproving(null), false);
    for (const phase of ["starting", "running", "cancelling"] as const) {
      assert.equal(isImproving({ ...newImprovement(ORIGINAL), phase }), true);
    }
  });

  it("does not change the previous state", () => {
    const state = newImprovement(ORIGINAL);
    applyImprovementEvent(state, { type: "job_done" });
    assert.equal(state.phase, "starting");
  });
});

describe("sameImage", () => {
  it("needs the same run and the same id", () => {
    assert.equal(sameImage(image("000", 1), image("000", 2)), true);
    assert.equal(sameImage(image("000", 1), image("001", 1)), false);
    assert.equal(sameImage(image("000", 1, "a"), image("000", 1, "b")), false);
  });
});

describe("withImproved", () => {
  const images = [image("001", 46), ORIGINAL];

  it("inserts an improved version in score order", () => {
    assert.deepEqual(ids(withImproved(images, [IMPROVED])), ["000-improved", "001", "000"]);
  });

  it("places a version with a lower score after its original", () => {
    assert.deepEqual(ids(withImproved(images, [image("000-improved", 10)])), [
      "001",
      "000",
      "000-improved",
    ]);
  });

  it("replaces a copy that is already there", () => {
    const merged = withImproved([...images, image("000-improved", 10)], [IMPROVED]);
    assert.deepEqual(ids(merged), ["000-improved", "001", "000"]);
    assert.equal(merged[0].score, 50);
  });

  it("ignores a version of an image it does not hold", () => {
    assert.deepEqual(ids(withImproved(images, [image("005-improved", 90)])), ["001", "000"]);
  });

  it("ignores the same id in another run", () => {
    assert.deepEqual(ids(withImproved(images, [image("000-improved", 90, "other")])), ["001", "000"]);
  });

  it("leaves the list it was given untouched", () => {
    const given = [...images];
    withImproved(given, [IMPROVED]);
    assert.deepEqual(ids(given), ["001", "000"]);
  });
});

describe("imageVersions", () => {
  const images = [IMPROVED, image("001", 46), ORIGINAL];

  it("finds the improved version of an original", () => {
    assert.deepEqual(imageVersions(ORIGINAL, images), { original: ORIGINAL, improved: IMPROVED });
  });

  it("finds the original of an improved version", () => {
    assert.deepEqual(imageVersions(IMPROVED, images), { original: ORIGINAL, improved: IMPROVED });
  });

  it("has no improved version for an image not improved", () => {
    assert.equal(imageVersions(images[1], images).improved, null);
  });

  it("has no original when it is not in the list", () => {
    assert.equal(imageVersions(IMPROVED, [IMPROVED]).original, null);
  });

  it("does not take the version of another run", () => {
    assert.equal(imageVersions(ORIGINAL, [image("000-improved", 90, "other")]).improved, null);
  });
});

describe("details view", () => {
  function render(
    shown: RunImage,
    versions?: { original: RunImage | null; improved: RunImage | null },
    improvement: ImprovementState | null = null,
  ): string {
    return renderToStaticMarkup(
      createElement(ImageDetails, { image: shown, onClose: noop, versions, improvement }),
    );
  }

  const IMPROVE = />Improve<\/button>/;
  const running = { ...newImprovement(ORIGINAL), phase: "running" as const };

  it("offers to improve an original", () => {
    const html = render(ORIGINAL);
    assert.match(html, IMPROVE);
    assert.doesNotMatch(html, /data-testid="comparison"/);
  });

  it("does not offer to improve an improved version", () => {
    assert.doesNotMatch(render(IMPROVED), IMPROVE);
  });

  it("shows both images and both scores once there are two versions", () => {
    const html = render(ORIGINAL, { original: ORIGINAL, improved: IMPROVED });
    assert.equal(html.match(/<img /g)?.length, 2);
    assert.ok(html.includes(`src="${api.imageUrl(ORIGINAL)}"`));
    assert.ok(html.includes(`src="${api.imageUrl(IMPROVED)}"`));
    assert.match(html, /Before: score 42/);
    assert.match(html, /After: score 50/);
    assert.doesNotMatch(html, IMPROVE);
  });

  it("shows one image when the original of a version is gone", () => {
    const html = render(IMPROVED, { original: null, improved: IMPROVED });
    assert.equal(html.match(/<img /g)?.length, 1);
  });

  it("replaces the button by progress and cancel while its job runs", () => {
    const state = applyImprovementEvent(running, {
      type: "progress",
      image_index: 0,
      step: 3,
      total_steps: 20,
    });
    const html = render(ORIGINAL, undefined, state);
    assert.doesNotMatch(html, IMPROVE);
    assert.match(html, /Step 3 of 20\./);
    assert.match(html, /<progress aria-label="Improvement progress"/);
    assert.match(html, /<button type="button"[^>]*>Cancel<\/button>/);
    assert.doesNotMatch(html, /disabled=""[^>]*>Cancel/);
  });

  it("cannot be cancelled before the backend has accepted the job", () => {
    const html = render(ORIGINAL, undefined, newImprovement(ORIGINAL));
    assert.match(html, /disabled=""[^>]*>Cancel/);
  });

  it("disables the button while another image is improved", () => {
    const html = render(image("001", 46), undefined, running);
    assert.match(html, /disabled=""[^>]*>Improve/);
    assert.match(html, /Another image is being improved\./);
    assert.doesNotMatch(html, /Waiting for the GPU/);
  });

  it("offers to try again after a failure, with the reason", () => {
    const failed = applyImprovementEvent(running, { type: "job_error", message: "out of memory" });
    const html = render(ORIGINAL, undefined, failed);
    assert.match(html, IMPROVE);
    assert.match(html, /role="alert"[^>]*>out of memory</);
  });
});

describe("gallery with improved versions", () => {
  function ready(shown: RunImage): JobEvent {
    return { type: "image_ready", image: shown };
  }

  it("hands the list of images to onOpen", () => {
    const gallery = [ready(ORIGINAL), ready(image("001", 46))].reduce(applyJobEvent, newGallery());
    const calls: [string, string[]][] = [];
    const tree = Gallery({
      gallery,
      onOpen: (shown, images) => calls.push([shown.id, ids(images)]),
    });
    const list = tree.props.children[1].props.children as { props: { children: { props: { onClick: () => void } } } }[];
    list[0].props.children.props.onClick();
    assert.deepEqual(calls, [["001", ["001", "000"]]]);
  });

  it("keeps the text of a tile to its score, and marks an improved one", () => {
    const gallery = [ready(ORIGINAL), ready(IMPROVED)].reduce(applyJobEvent, newGallery());
    const html = renderToStaticMarkup(createElement(Gallery, { gallery, onOpen: noop }));
    assert.match(html, /<span class="[^"]*content-\[&#x27;Improved&#x27;\][^"]*">Score 50<\/span>/);
    assert.match(html, /<span class="block px-2 py-1 text-sm font-medium ">Score 42<\/span>/);
  });
});

describe("history with improved versions", () => {
  function run(images: RunImage[], count: number): Run {
    return {
      id: "20260102-090500-abcdef",
      content: "https://example.com",
      prompt: "a quiet forest",
      count,
      created_at: "2026-01-02T09:05:30.123456",
      images,
    } as Run;
  }

  function row(given: Run): string {
    return renderToStaticMarkup(createElement(RunList, { runs: [given], onReopen: noop }));
  }

  it("does not count an improved version among the images of the run", () => {
    assert.match(row(run([IMPROVED, ORIGINAL, image("001", 30)], 2)), /, 2 images, best score 50/);
  });

  it("still says when images are missing", () => {
    assert.match(row(run([IMPROVED, ORIGINAL], 2)), /, 1 of 2 images, best score 50/);
  });
});

describe("improvement on the fake backend", () => {
  const backend = new FakeBackend();
  let baseUrl = "";
  let client: ApiClient = createApiClient("http://unused");

  before(async () => {
    baseUrl = await backend.listen(0);
    client = createApiClient(baseUrl);
  });
  beforeEach(() => configure(baseUrl, { successfulReads: [10] }));
  after(async () => {
    await backend.close();
  });

  async function improveOne(): Promise<{ events: JobEvent[]; run_id: string }> {
    const { job_id, run_id } = await client.startJob({ ...BODY, count: 1 });
    await collectJob(client, job_id);
    const started = await client.improveImage(run_id, "000");
    return { events: await collectJob(client, started.job_id), run_id };
  }

  it("builds the state from a real stream of events", async () => {
    const { events } = await improveOne();
    const state = play(events);
    assert.equal(state.phase, "done");
    assert.equal(improvementText(state), "Improvement finished.");
    assert.deepEqual(state.progress, { step: 20, totalSteps: 20 });
  });

  it("ends with the message of improvementError, and saves nothing", async () => {
    await configure(baseUrl, { successfulReads: [10], improvementError: "out of memory" });
    const { events, run_id } = await improveOne();

    assert.deepEqual(types(events), ["job_started", "progress", "job_error"]);
    assert.equal(play(events).message, "out of memory");
    assert.deepEqual(ids((await client.getRun(run_id)).images), ["000"]);
  });
});
