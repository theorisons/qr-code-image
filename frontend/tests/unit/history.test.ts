import assert from "node:assert/strict";
import { after, before, beforeEach, describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { FakeBackend } from "../../fake-backend/server.ts";
import type { ApiClient, Run, RunImage } from "../../lib/api.ts";
import { API_URL, createApiClient } from "../../lib/api.ts";
import { galleryFromRun, progressText } from "../../lib/gallery.ts";
import { NotFound, ReopenedRun, RunList } from "../../components/History.tsx";
import { collectJob, BODY, configure } from "./helpers.ts";

const noop = () => {};

function image(id: string, score: number): RunImage {
  return { id, score, url: `/api/runs/r/images/${id}/file` } as RunImage;
}

function run(fields: Partial<Run> = {}): Run {
  return {
    id: "20260102-090500-abcdef",
    content: "https://example.com",
    prompt: "a quiet forest",
    count: 3,
    created_at: "2026-01-02T09:05:30.123456",
    images: [image("001", 83), image("000", 50), image("002", 25)],
    ...fields,
  } as Run;
}

function renderList(runs: Run[]): string {
  return renderToStaticMarkup(createElement(RunList, { runs }));
}

function renderReopened(shown: Run): string {
  return renderToStaticMarkup(createElement(ReopenedRun, { run: shown, onOpen: noop }));
}

function matches(html: string, pattern: RegExp): string[] {
  return [...html.matchAll(pattern)].map((found) => found[1]);
}

const runIds = (html: string) => matches(html, /data-testid="history-run" data-run-id="([^"]+)"/g);
const imageIds = (html: string) => matches(html, /data-testid="gallery-image" data-image-id="([^"]+)"/g);
const scores = (html: string) => matches(html, /Score (\d+)/g).map(Number);

describe("galleryFromRun", () => {
  it("is a finished gallery with no progress", () => {
    const gallery = galleryFromRun(run());
    assert.equal(gallery.phase, "done");
    assert.equal(gallery.progress, null);
    assert.equal(gallery.total, 3);
    assert.equal(progressText(gallery), "Done: 3 images.");
  });

  it("sorts by score, best first, then by id, whatever order it is given", () => {
    const given = run({ images: [image("002", 70), image("003", 90), image("000", 70), image("001", 10)] });
    assert.deepEqual(
      galleryFromRun(given).images.map((found) => found.id),
      ["003", "000", "002", "001"],
    );
  });

  it("leaves the run it was given untouched", () => {
    const given = run({ images: [image("000", 10), image("001", 90)] });
    galleryFromRun(given);
    assert.deepEqual(given.images.map((found) => found.id), ["000", "001"]);
  });
});

describe("RunList", () => {
  it("shows a clear message and no list when there is no run", () => {
    const html = renderList([]);
    assert.match(html, /data-testid="history-empty"/);
    assert.match(html, /No past runs yet/);
    assert.doesNotMatch(html, /<ol/);
  });

  it("has no message when there are runs", () => {
    assert.doesNotMatch(renderList([run()]), /history-empty/);
  });

  it("keeps the order of the API", () => {
    const html = renderList([run({ id: "b" }), run({ id: "a" }), run({ id: "c" })]);
    assert.deepEqual(runIds(html), ["b", "a", "c"]);
  });

  it("shows the prompt, the content, the local date, the image count and the best score", () => {
    const html = renderList([run()]);
    assert.match(html, /a quiet forest/);
    assert.match(html, /https:\/\/example\.com/);
    assert.match(html, /2026-01-02 09:05, 3 images, best score 83/);
  });

  it("says when a run kept only part of its images", () => {
    const html = renderList([run({ count: 4, images: [image("000", 50)] })]);
    assert.match(html, /1 of 4 images/);
  });

  it("uses the singular for one image", () => {
    assert.match(renderList([run({ count: 1, images: [image("000", 50)] })]), /, 1 image, /);
  });

  it("makes each run a link to its own URL, with the best image as thumbnail", () => {
    const html = renderList([run(), run({ id: "20260103-100000-123456" })]);
    assert.deepEqual(matches(html, /<a [^>]*href="([^"]+)"/g), [
      "/history/20260102-090500-abcdef",
      "/history/20260103-100000-123456",
    ]);
    assert.doesNotMatch(html, /<button/);
    assert.ok(html.includes(`src="${API_URL}/api/runs/r/images/001/file"`));
  });
});

describe("ReopenedRun", () => {
  it("shows the images sorted by score, best first", () => {
    const html = renderReopened(
      run({ images: [image("000", 25), image("001", 100), image("002", 58), image("003", 75)] }),
    );
    assert.deepEqual(imageIds(html), ["001", "003", "002", "000"]);
    assert.deepEqual(scores(html), [100, 75, 58, 25]);
  });

  it("shows what the run was, finished, with a way back", () => {
    const html = renderReopened(run());
    assert.match(html, /a quiet forest/);
    assert.match(html, /https:\/\/example\.com/);
    assert.match(html, /<a [^>]*href="\/history"[^>]*>Back to history<\/a>/);
    assert.match(html, /Done: 3 images\./);
    assert.doesNotMatch(html, /<progress/);
  });
});

describe("NotFound", () => {
  it("says what was not found and links back to the history", () => {
    const html = renderToStaticMarkup(createElement(NotFound, { message: "Run x was not found." }));
    assert.match(html, /data-testid="not-found"/);
    assert.match(html, /Run x was not found\./);
    assert.match(html, /<a [^>]*href="\/history"[^>]*>Back to history<\/a>/);
  });
});

describe("history with the fake backend", () => {
  const backend = new FakeBackend();
  let baseUrl: string;
  let client: ApiClient;

  before(async () => {
    baseUrl = await backend.listen(0);
    client = createApiClient(baseUrl);
  });
  after(() => backend.close());
  beforeEach(() => configure(baseUrl));

  it("shows the empty message when the backend has no run", async () => {
    assert.match(renderList(await client.listRuns()), /No past runs yet/);
  });

  it("lists seeded runs newest first, whatever order they were created in", async () => {
    await configure(baseUrl, {
      runs: [
        { created_at: "2026-01-02T10:00:00.000000", successfulReads: [12], prompt: "middle" },
        { created_at: "2026-01-03T10:00:00.000000", successfulReads: [12], prompt: "newest" },
        { created_at: "2026-01-01T10:00:00.000000", successfulReads: [12], prompt: "oldest" },
      ],
    });
    const runs = await client.listRuns();
    const html = renderList(runs);
    assert.deepEqual(
      runs.map((found) => found.prompt),
      ["newest", "middle", "oldest"],
    );
    assert.deepEqual(runIds(html), runs.map((found) => found.id));
    assert.ok(html.indexOf("newest") < html.indexOf("middle"));
    assert.ok(html.indexOf("middle") < html.indexOf("oldest"));
  });

  it("reopens a seeded run with its images sorted by score", async () => {
    await configure(baseUrl, {
      runs: [{ created_at: "2026-01-02T10:00:00.000000", successfulReads: [6, 24, 12, 18] }],
    });
    const [found] = await client.listRuns();
    const html = renderReopened(found);
    assert.deepEqual(imageIds(html), ["001", "003", "002", "000"]);
    assert.deepEqual(scores(html), [100, 75, 50, 25]);
  });

  it("lists a run just generated first, and reopens it sorted", async () => {
    await configure(baseUrl, {
      successfulReads: [6, 24, 12],
      runs: [{ created_at: "2020-01-01T10:00:00.000000", successfulReads: [12] }],
    });
    const { job_id, run_id } = await client.startJob(BODY);
    await collectJob(client, job_id);

    const runs = await client.listRuns();
    assert.equal(runs.length, 2);
    assert.equal(runs[0].id, run_id);
    assert.deepEqual(scores(renderReopened(runs[0])), [100, 50, 25]);
  });

  it("leaves out a run that has no image yet", async () => {
    await configure(baseUrl, { hold: true });
    await client.startJob(BODY);
    assert.match(renderList(await client.listRuns()), /No past runs yet/);
  });
});
