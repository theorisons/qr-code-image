import assert from "node:assert/strict";
import { after, before, beforeEach, describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { FakeBackend } from "../../fake-backend/server.ts";
import { createApiClient } from "../../lib/api.ts";
import type { ApiClient, RunParameters } from "../../lib/api.ts";
import type { FormValues } from "../../lib/run-form.ts";
import {
  checkForm,
  CONTENT_BYTES,
  contentWarning,
  initialValues,
  STRENGTH,
  toJobRequest,
} from "../../lib/run-form.ts";
import { RunForm } from "../../components/RunForm.tsx";
import type { RunStatus } from "../../components/RunForm.tsx";
import { configure } from "./helpers.ts";

// Unlike the real values, so a default written into the form would be caught.
const DEFAULTS: RunParameters = {
  steps: 17,
  guidance_scale: 6.25,
  controlnet_scale: 1.45,
  negative_prompt: "from the backend",
  ec: "Q",
};
const MAX_COUNT = 20;

function filled(changes: Partial<FormValues> = {}): FormValues {
  return { ...initialValues(DEFAULTS), content: "https://a.io", prompt: "a forest", ...changes };
}

function render(status: RunStatus = "idle", error: string | null = null): string {
  return renderToStaticMarkup(
    createElement(RunForm, {
      defaults: DEFAULTS,
      maxCount: MAX_COUNT,
      status,
      error,
      onGenerate: () => {},
      onCancel: () => {},
    }),
  );
}

function tag(html: string, id: string): string {
  const found = html.match(new RegExp(`<[a-z]+ [^>]*id="${id}"[^>]*>`));
  assert.ok(found, `no element with id ${id}`);
  return found[0];
}

function button(html: string, type: string): string {
  const found = html.match(new RegExp(`<button [^>]*type="${type}"[^>]*>([^<]*)<`));
  assert.ok(found, `no ${type} button`);
  return found[0];
}

describe("run form checks", () => {
  it("accepts a filled form", () => {
    assert.deepEqual(checkForm(filled(), MAX_COUNT), {});
  });

  for (const blank of ["", "   ", "\n"]) {
    it(`blocks the content ${JSON.stringify(blank)} with a message`, () => {
      assert.deepEqual(Object.keys(checkForm(filled({ content: blank }), MAX_COUNT)), ["content"]);
    });

    it(`blocks the prompt ${JSON.stringify(blank)} with a message`, () => {
      assert.deepEqual(Object.keys(checkForm(filled({ prompt: blank }), MAX_COUNT)), ["prompt"]);
    });
  }

  it("reports content and prompt together on an empty form", () => {
    const errors = checkForm(initialValues(DEFAULTS), MAX_COUNT);
    assert.deepEqual(Object.keys(errors), ["content", "prompt"]);
    assert.ok(errors.content && errors.content.length > 0);
    assert.ok(errors.prompt && errors.prompt.length > 0);
  });

  for (const count of ["", "0", "21", "1.5", "-1", "many"]) {
    it(`refuses ${JSON.stringify(count)} images`, () => {
      assert.deepEqual(Object.keys(checkForm(filled({ count }), MAX_COUNT)), ["count"]);
    });
  }

  for (const count of ["1", "20"]) {
    it(`allows ${count} images`, () => {
      assert.deepEqual(checkForm(filled({ count }), MAX_COUNT), {});
    });
  }

  for (const steps of ["", "0", "2.5"]) {
    it(`refuses ${JSON.stringify(steps)} steps`, () => {
      assert.deepEqual(Object.keys(checkForm(filled({ steps }), MAX_COUNT)), ["steps"]);
    });
  }

  for (const guidance_scale of ["", "-1", "x"]) {
    it(`refuses the guidance ${JSON.stringify(guidance_scale)}`, () => {
      assert.deepEqual(Object.keys(checkForm(filled({ guidance_scale }), MAX_COUNT)), [
        "guidance_scale",
      ]);
    });
  }

  for (const seed of ["-1", "1.5", String(2 ** 32)]) {
    it(`refuses the seed ${seed}`, () => {
      assert.deepEqual(Object.keys(checkForm(filled({ seed }), MAX_COUNT)), ["seed"]);
    });
  }

  for (const seed of ["", "0", String(2 ** 32 - 1)]) {
    it(`allows the seed ${JSON.stringify(seed)}`, () => {
      assert.deepEqual(checkForm(filled({ seed }), MAX_COUNT), {});
    });
  }
});

describe("job request", () => {
  it("sends the defaults of the backend when nothing changed", () => {
    assert.deepEqual(toJobRequest(filled()), {
      content: "https://a.io",
      prompt: "a forest",
      count: 2,
      advanced: {
        steps: 17,
        guidance_scale: 6.25,
        controlnet_scale: 1.45,
        negative_prompt: "from the backend",
        ec: "Q",
      },
    });
  });

  it("leaves the seed out when it is empty, and sends 0 as a seed", () => {
    assert.equal("seed" in toJobRequest(filled({ seed: " " })).advanced!, false);
    assert.equal(toJobRequest(filled({ seed: "0" })).advanced!.seed, 0);
  });

  it("trims content and prompt", () => {
    const request = toJobRequest(filled({ content: "  https://a.io ", prompt: " a forest\n" }));
    assert.equal(request.content, "https://a.io");
    assert.equal(request.prompt, "a forest");
  });
});

describe("content warning", () => {
  it("says nothing about short content", () => {
    assert.equal(contentWarning("https://example.com", "H"), null);
    assert.equal(contentWarning("", "H"), null);
  });

  for (const ec of ["L", "M", "Q", "H"] as const) {
    const { comfortable, most } = CONTENT_BYTES[ec];

    it(`warns from just above the comfortable length at level ${ec}`, () => {
      assert.equal(contentWarning("a".repeat(comfortable), ec), null);
      assert.match(contentWarning("a".repeat(comfortable + 1), ec)!, /harder to hide/);
      assert.match(contentWarning("a".repeat(most), ec)!, /harder to hide/);
    });

    it(`says that content above the limit of level ${ec} will be refused`, () => {
      assert.match(contentWarning("a".repeat(most + 1), ec)!, /probably be refused/);
    });
  }

  it("counts bytes, not characters", () => {
    assert.match(contentWarning("é".repeat(30), "H")!, /60 of 58 bytes/);
  });

  it("depends on the error correction", () => {
    const content = "a".repeat(60);
    assert.match(contentWarning(content, "H")!, /refused/);
    assert.match(contentWarning(content, "Q")!, /harder to hide/);
    assert.equal(contentWarning(content, "L"), null);
  });
});

describe("run form rendering", () => {
  it("has its Advanced section closed by default", () => {
    const details = render().match(/<details[^>]*>\s*<summary[^>]*>([^<]*)</);
    assert.ok(details);
    assert.equal(details[1], "Advanced");
    assert.doesNotMatch(details[0], /\bopen\b/);
  });

  it("fills Advanced with the defaults of the backend", () => {
    const html = render();
    assert.match(tag(html, "steps"), /value="17"/);
    assert.match(tag(html, "guidance_scale"), /value="6.25"/);
    assert.match(tag(html, "controlnet_scale"), /value="1.45"/);
    assert.match(tag(html, "negative_prompt"), /value="from the backend"/);
    assert.match(html, /<option value="Q" selected="">/);
    assert.match(tag(html, "seed"), /value=""/);
  });

  it("has a slider from Discreet to Readable over the ControlNet strength", () => {
    const html = render();
    const slider = tag(html, "controlnet_scale");
    assert.match(slider, /type="range"/);
    assert.match(slider, new RegExp(`min="${STRENGTH.min}"`));
    assert.equal(STRENGTH.min, 1.1);
    assert.match(slider, new RegExp(`max="${STRENGTH.max}"`));
    assert.equal(STRENGTH.max, 1.5);
    assert.ok(html.indexOf(">Discreet<") < html.indexOf(">Readable<"));
    assert.ok(html.includes(">Discreet<"));
  });

  it("offers each error correction level", () => {
    const html = render();
    for (const level of ["L", "M", "Q", "H"]) {
      assert.match(html, new RegExp(`<option value="${level}"`));
    }
  });

  it("has every field of the brief, each with a label", () => {
    const html = render();
    for (const id of [
      "content",
      "prompt",
      "count",
      "controlnet_scale",
      "ec",
      "steps",
      "guidance_scale",
      "negative_prompt",
      "seed",
    ]) {
      tag(html, id);
      assert.match(html, new RegExp(`<label for="${id}"`));
    }
  });

  it("keeps the browser's own validation off, so its messages are the form's", () => {
    assert.match(render(), /<form [^>]*novalidate/i);
  });

  it("hints that prompts work best in English", () => {
    assert.match(render(), /Prompts work best in English/);
  });

  it("limits the number of images to the maximum of the backend", () => {
    assert.match(tag(render(), "count"), /max="20"/);
  });

  it("offers Generate and keeps Cancel disabled when idle", () => {
    const html = render("idle");
    assert.doesNotMatch(button(html, "submit"), / disabled=""/);
    assert.match(button(html, "submit"), />Generate</);
    assert.match(button(html, "button"), / disabled=""/);
    assert.match(button(html, "button"), />Cancel</);
  });

  it("disables Generate and allows Cancel while running", () => {
    const html = render("running");
    assert.match(button(html, "submit"), / disabled=""/);
    assert.doesNotMatch(button(html, "button"), / disabled=""/);
  });

  for (const status of ["starting", "cancelling"] as const) {
    it(`disables both buttons while ${status}`, () => {
      const html = render(status);
      assert.match(button(html, "submit"), / disabled=""/);
      assert.match(button(html, "button"), / disabled=""/);
    });
  }

  it("shows why a run failed", () => {
    assert.match(render("idle", "Out of memory"), /role="alert"[^>]*>Out of memory</);
  });
});

describe("run form against the fake backend", () => {
  let backend: FakeBackend;
  let baseUrl: string;
  let client: ApiClient;

  before(async () => {
    backend = new FakeBackend();
    baseUrl = await backend.listen(0);
    client = createApiClient(baseUrl);
  });

  after(() => backend.close());

  beforeEach(() => configure(baseUrl));

  it("gets defaults that sit on the slider", async () => {
    const { defaults, max_count } = await client.getSystem();
    assert.equal(max_count, 20);
    assert.ok(defaults.controlnet_scale >= STRENGTH.min);
    assert.ok(defaults.controlnet_scale <= STRENGTH.max);
  });

  it("has an untouched form accepted, running with the defaults", async () => {
    const { defaults } = await client.getSystem();
    const values = { ...initialValues(defaults), content: "https://a.io", prompt: "a forest" };
    const { run_id } = await client.startJob(toJobRequest(values));
    assert.deepEqual((await client.getRun(run_id)).parameters, defaults);
  });

  for (const ec of ["L", "M", "Q", "H"] as const) {
    it(`agrees with the backend on the longest content at level ${ec}`, async () => {
      const { defaults } = await client.getSystem();
      const { most } = CONTENT_BYTES[ec];
      const request = (length: number) =>
        toJobRequest({
          ...initialValues(defaults),
          content: "a".repeat(length),
          prompt: "a forest",
          ec,
        });
      await client.startJob(request(most));
      await assert.rejects(client.startJob(request(most + 1)), { status: 400 });
    });
  }
});
