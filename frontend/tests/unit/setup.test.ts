import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import type { RunParameters, SetupEvent } from "../../lib/api.ts";
import type { SetupState } from "../../lib/setup.ts";
import { applySetupEvent, newSetup, setupFraction, setupText } from "../../lib/setup.ts";
import { ModelSetup } from "../../components/ModelSetup.tsx";
import { RunForm } from "../../components/RunForm.tsx";

const noop = () => {};

function after(...events: SetupEvent[]): SetupState {
  return events.reduce(applySetupEvent, newSetup());
}

const progress = (downloaded_bytes: number, total_bytes: number): SetupEvent => ({
  type: "download_progress",
  downloaded_bytes,
  total_bytes,
});

describe("setup state", () => {
  it("starts downloading, with an unknown size", () => {
    const state = newSetup();
    assert.equal(state.phase, "downloading");
    assert.equal(setupFraction(state), undefined);
    assert.equal(setupText(state), "Preparing the download…");
  });

  it("follows the progress", () => {
    const state = after(progress(1, 4), progress(3_000_000_000, 4_000_000_000));
    assert.equal(state.phase, "downloading");
    assert.equal(setupFraction(state), 0.75);
    assert.equal(setupText(state), "Downloading the models: 3.0 GB of 4.0 GB (75%)");
  });

  it("shows small sizes in megabytes", () => {
    assert.equal(
      setupText(after(progress(250_000_000, 500_000_000))),
      "Downloading the models: 250 MB of 500 MB (50%)",
    );
  });

  it("does not show 100% before everything has arrived", () => {
    assert.match(setupText(after(progress(3_999_000_000, 4_000_000_000))), /\(99%\)$/);
  });

  it("never goes past the end, and copes with a size of zero", () => {
    assert.equal(setupFraction(after(progress(9, 4))), 1);
    assert.equal(setupFraction(after(progress(0, 0))), undefined);
  });

  it("ends done", () => {
    assert.equal(after(progress(1, 4), { type: "job_done" }).phase, "done");
    assert.equal(after({ type: "job_done" }).phase, "done");
  });

  it("ends failed with the message of the backend", () => {
    const state = after(progress(1, 4), { type: "job_error", message: "No network" });
    assert.equal(state.phase, "failed");
    assert.equal(state.message, "No network");
  });
});

describe("ModelSetup", () => {
  const render = (setup: SetupState) =>
    renderToStaticMarkup(createElement(ModelSetup, { setup, onRetry: noop }));

  it("shows a bar at the fraction reached, and no retry", () => {
    const html = render(after(progress(1, 4)));
    assert.match(html, /<progress[^>]*value="0.25"/);
    assert.doesNotMatch(html, /Try again/);
    assert.doesNotMatch(html, /role="alert"/);
  });

  it("shows a moving bar while the size is unknown", () => {
    assert.doesNotMatch(render(newSetup()), /<progress[^>]*value=/);
  });

  it("shows the error and a retry, without a bar", () => {
    const html = render(after(progress(1, 4), { type: "job_error", message: "No network" }));
    assert.match(html, /role="alert"/);
    assert.match(html, /No network/);
    assert.match(html, /Try again/);
    assert.doesNotMatch(html, /<progress/);
  });
});

describe("RunForm lock", () => {
  const defaults: RunParameters = {
    steps: 30,
    guidance_scale: 7.5,
    controlnet_scale: 1.3,
    negative_prompt: "",
    ec: "H",
  };
  const render = (locked: boolean | undefined) =>
    renderToStaticMarkup(
      createElement(RunForm, {
        defaults,
        maxCount: 20,
        status: "idle",
        locked,
        error: null,
        onGenerate: noop,
        onCancel: noop,
      }),
    );

  it("disables the whole form when locked", () => {
    assert.match(render(true), /<fieldset[^>]*disabled/);
  });

  it("leaves it open otherwise", () => {
    assert.doesNotMatch(render(false), /<fieldset[^>]*disabled/);
    assert.doesNotMatch(render(undefined), /<fieldset[^>]*disabled/);
  });
});
