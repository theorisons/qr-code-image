import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { RunForm } from "../../components/RunForm.tsx";
import type { RunParameters } from "../../lib/api.ts";
import type { FormValues, MachineLoad } from "../../lib/run-form.ts";
import {
  estimateSeconds,
  formatDuration,
  initialValues,
  LOAD_THRESHOLDS,
  loadWarnings,
} from "../../lib/run-form.ts";

const DEFAULTS: RunParameters = {
  steps: 30,
  guidance_scale: 7.5,
  controlnet_scale: 1.3,
  negative_prompt: "",
  ec: "H",
};
const MAX_COUNT = 20;
const BIG_MAC: MachineLoad = {
  ram_gib: 64,
  preset: { name: "32 GB", min_ram_gib: 32, precision: "float32", mps_memory_fraction: 1 },
  seconds_per_image: 88.8,
};
const SMALL_MAC: MachineLoad = {
  ram_gib: 16,
  preset: { name: "16 GB", min_ram_gib: 16, precision: "float16", mps_memory_fraction: 0.9 },
  seconds_per_image: 75.2,
};
const TOO_SMALL_MAC: MachineLoad = { ram_gib: 8, preset: null, seconds_per_image: null };

function values(changes: Partial<FormValues> = {}): FormValues {
  return { ...initialValues(DEFAULTS), ...changes };
}

function estimate(changes: Partial<FormValues>, machine = BIG_MAC): number | null {
  return estimateSeconds(values(changes), DEFAULTS, machine, MAX_COUNT);
}

function warnings(changes: Partial<FormValues> = {}, machine = BIG_MAC): string[] {
  return loadWarnings(values(changes), machine, MAX_COUNT);
}

function close(actual: number | null, expected: number) {
  assert.ok(actual !== null, "no estimate");
  assert.ok(Math.abs(actual - expected) < 1e-6, `${actual} is not ${expected}`);
}

describe("run estimate", () => {
  it("is the measured time of one image at the default steps", () => {
    close(estimate({ count: "1", steps: "30" }), 88.8);
    close(estimate({ count: "1", steps: "30" }, SMALL_MAC), 75.2);
  });

  it("grows with the count", () => {
    close(estimate({ count: "2", steps: "30" }), 177.6);
    close(estimate({ count: "10", steps: "30" }), 888);
  });

  it("follows the steps", () => {
    close(estimate({ count: "1", steps: "15" }), 44.4);
    close(estimate({ count: "1", steps: "60" }), 177.6);
    close(estimate({ count: "3", steps: "60" }), 532.8);
  });

  it("scales from the steps the backend gives as default", () => {
    const seconds = estimateSeconds(
      values({ count: "1", steps: "20" }),
      { ...DEFAULTS, steps: 10 },
      BIG_MAC,
      MAX_COUNT,
    );
    close(seconds, 177.6);
  });

  for (const count of ["", "0", "21", "1.5", "many"]) {
    it(`gives none for ${JSON.stringify(count)} images`, () => {
      assert.equal(estimate({ count }), null);
    });
  }

  for (const steps of ["", "0", "2.5"]) {
    it(`gives none for ${JSON.stringify(steps)} steps`, () => {
      assert.equal(estimate({ steps }), null);
    });
  }

  it("gives none when the backend has no measured time for this Mac", () => {
    assert.equal(estimate({}, TOO_SMALL_MAC), null);
  });
});

describe("duration text", () => {
  const cases: [number, string][] = [
    [3, "less than a minute"],
    [54, "less than a minute"],
    [55, "about 1 min"],
    [88.8, "about 1 min 30 s"],
    [177.6, "about 3 min"],
    [183.5, "about 3 min"],
    [190, "about 3 min 10 s"],
    [1776, "about 29 min 40 s"],
    [3599, "about 1 h"],
    [3600, "about 1 h"],
    [5328, "about 1 h 29 min"],
    [7200, "about 2 h"],
  ];
  for (const [seconds, text] of cases) {
    it(`shows ${seconds} s as "${text}"`, () => {
      assert.equal(formatDuration(seconds), text);
    });
  }
});

describe("load warnings", () => {
  it("documents the thresholds it applies", () => {
    assert.deepEqual(LOAD_THRESHOLDS, { count: 8, steps: 50, lowRamPresetBelowGib: 32 });
  });

  it("stays silent on the defaults of a large Mac", () => {
    assert.deepEqual(warnings(), []);
  });

  it("stays silent at the thresholds", () => {
    assert.deepEqual(warnings({ count: "8", steps: "50" }), []);
  });

  it("warns just above the count threshold, and names the count", () => {
    const found = warnings({ count: "9" });
    assert.equal(found.length, 1);
    assert.match(found[0], /^9 images is a large batch/);
  });

  it("warns just above the steps threshold, and names the steps", () => {
    const found = warnings({ steps: "51" });
    assert.equal(found.length, 1);
    assert.match(found[0], /^51 steps is a lot/);
  });

  it("gives one warning for each reason", () => {
    assert.equal(warnings({ count: "20", steps: "100" }).length, 2);
    assert.equal(warnings({ count: "20", steps: "100" }, SMALL_MAC).length, 3);
  });

  it("warns on the low RAM preset whatever the count and the steps", () => {
    const found = warnings({ count: "1", steps: "10" }, SMALL_MAC);
    assert.equal(found.length, 1);
    assert.match(found[0], /^This Mac has 16 GB of RAM/);
  });

  it("warns that a run will fail below the minimum RAM", () => {
    const found = warnings({}, TOO_SMALL_MAC);
    assert.equal(found.length, 1);
    assert.match(found[0], /8 GB of RAM.*will fail/);
  });

  for (const count of ["", "21", "1.5", "many"]) {
    it(`leaves ${JSON.stringify(count)} images to the form check`, () => {
      assert.deepEqual(warnings({ count }), []);
    });
  }

  for (const steps of ["", "0", "2.5"]) {
    it(`leaves ${JSON.stringify(steps)} steps to the form check`, () => {
      assert.deepEqual(warnings({ steps }), []);
    });
  }
});

describe("RunForm load display", () => {
  function render(machine?: MachineLoad): string {
    return renderToStaticMarkup(
      createElement(RunForm, {
        defaults: DEFAULTS,
        maxCount: MAX_COUNT,
        status: "idle",
        machine,
        error: null,
        onGenerate: () => {},
        onCancel: () => {},
      }),
    );
  }

  it("shows the estimate of the initial values", () => {
    assert.match(render(BIG_MAC), /data-testid="run-estimate"[^>]*>Estimated generation time: about 3 min</);
  });

  it("shows no warning on a large Mac at the defaults", () => {
    assert.doesNotMatch(render(BIG_MAC), /data-testid="load-warning"/);
  });

  it("shows the low RAM warning at once", () => {
    assert.match(render(SMALL_MAC), /data-testid="load-warning"[^>]*>This Mac has 16 GB of RAM/);
  });

  it("shows neither without knowing the Mac", () => {
    const html = render();
    assert.doesNotMatch(html, /run-estimate/);
    assert.doesNotMatch(html, /load-warning/);
  });
});
