import assert from "node:assert/strict";
import { after, before, describe, it } from "node:test";

import { FakeBackend } from "../../fake-backend/server.ts";
import type { Run, RunImage } from "../../lib/api.ts";
import { ApiError, createApiClient } from "../../lib/api.ts";
import {
  HISTORY_PATH,
  imageOf,
  imagePath,
  isNotFound,
  NEW_RUN_PATH,
  runPath,
  viewOf,
} from "../../lib/routes.ts";
import { configure } from "./helpers.ts";

const RUN_ID = "20261126-081353-d17521";

describe("paths", () => {
  it("are / for a new run and /history for the list", () => {
    assert.equal(NEW_RUN_PATH, "/");
    assert.equal(HISTORY_PATH, "/history");
  });

  it("give a run and an image of it their own URL", () => {
    assert.equal(runPath(RUN_ID), `/history/${RUN_ID}`);
    assert.equal(imagePath(RUN_ID, "003"), `/history/${RUN_ID}/003`);
  });

  it("encode what could break the URL", () => {
    assert.equal(runPath("a/b?c"), "/history/a%2Fb%3Fc");
    assert.equal(imagePath("r", "../x"), "/history/r/..%2Fx");
  });
});

describe("viewOf", () => {
  it("is the new run on / only", () => {
    assert.equal(viewOf("/"), "new");
  });

  it("is the history on every URL under /history", () => {
    for (const pathname of ["/history", runPath(RUN_ID), imagePath(RUN_ID, "000"), "/history/unknown"]) {
      assert.equal(viewOf(pathname), "history", pathname);
    }
  });

  it("is neither on another URL", () => {
    for (const pathname of ["/historyx", "/other", "/new"]) {
      assert.equal(viewOf(pathname), null, pathname);
    }
  });
});

describe("isNotFound", () => {
  it("is true for an unknown or a malformed id", () => {
    assert.equal(isNotFound(new ApiError(404, "no such run")), true);
    assert.equal(isNotFound(new ApiError(400, "invalid run id")), true);
  });

  it("is false when the backend cannot be reached or fails", () => {
    assert.equal(isNotFound(new ApiError(0, "not reachable")), false);
    assert.equal(isNotFound(new ApiError(500, "boom")), false);
    assert.equal(isNotFound(new Error("other")), false);
    assert.equal(isNotFound(null), false);
  });
});

describe("imageOf", () => {
  const image = (id: string) => ({ id }) as RunImage;
  const run = { id: RUN_ID, images: [image("001"), image("000")] } as Run;

  it("is null when the URL names no image", () => {
    assert.equal(imageOf(run, undefined), null);
  });

  it("is the image the URL names", () => {
    assert.equal(imageOf(run, "000"), run.images[1]);
  });

  it("is undefined when the run has no such image", () => {
    assert.equal(imageOf(run, "002"), undefined);
  });
});

describe("not found with the fake backend", () => {
  const backend = new FakeBackend();
  let baseUrl: string;

  before(async () => {
    baseUrl = await backend.listen(0);
  });
  after(() => backend.close());

  async function failure(runId: string): Promise<unknown> {
    await configure(baseUrl);
    return createApiClient(baseUrl).getRun(runId).then(
      () => assert.fail("the run was found"),
      (error: unknown) => error,
    );
  }

  it("covers an unknown run", async () => {
    assert.equal(isNotFound(await failure(RUN_ID)), true);
  });

  it("covers a malformed run id", async () => {
    assert.equal(isNotFound(await failure("not-a-run")), true);
  });
});
