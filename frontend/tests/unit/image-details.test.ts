import assert from "node:assert/strict";
import { after, before, beforeEach, describe, it } from "node:test";
import { createElement } from "react";
import type { ReactElement, ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { FakeBackend } from "../../fake-backend/server.ts";
import type { ApiClient, RunImage, ScoreReport } from "../../lib/api.ts";
import { API_URL, api, createApiClient } from "../../lib/api.ts";
import { applyJobEvent, newGallery } from "../../lib/gallery.ts";
import { Gallery } from "../../components/Gallery.tsx";
import { ImageDetails } from "../../components/ImageDetails.tsx";
import { BODY, collectJob, configure } from "./helpers.ts";

const CONDITIONS = ["full", "half", "small", "blur", "jpeg", "rotate", "perspective", "low_contrast"];
const READERS = ["apple_vision", "zxing", "wechat"];

const MIXED_REPORT: ScoreReport = {
  score: 33,
  successful_reads: 1,
  total_reads: 3,
  expected: "https://example.com",
  conditions: [
    {
      name: "full",
      label: "Full image",
      passed: 1,
      total: 3,
      reads: [
        { reader: "apple_vision", status: "ok", decoded: "https://example.com" },
        { reader: "zxing", status: "wrong_content", decoded: "https://other.example" },
        { reader: "wechat", status: "not_found", decoded: null },
      ],
    },
  ],
};

function imageWith(report: ScoreReport): RunImage {
  return {
    id: "000",
    run_id: "20260101-120000-abcdef",
    url: "/api/runs/20260101-120000-abcdef/images/000/file",
    score: report.score,
    report,
    seed: 7,
    improved_from: null,
  } as RunImage;
}

function render(image: RunImage): string {
  return renderToStaticMarkup(createElement(ImageDetails, { image, onClose: () => {} }));
}

interface Cell {
  condition: string;
  reader: string;
  status: string;
  html: string;
}

function cells(html: string): Cell[] {
  const pattern =
    /<td data-testid="read-cell" data-condition="([^"]+)" data-reader="([^"]+)" data-status="([^"]+)"[^>]*>(.*?)<\/td>/g;
  return [...html.matchAll(pattern)].map(([, condition, reader, status, content]) => ({
    condition,
    reader,
    status,
    html: content,
  }));
}

function cellOf(html: string, reader: string): Cell {
  const found = cells(html).find((cell) => cell.reader === reader);
  assert.ok(found, `no cell for ${reader}`);
  return found;
}

function downloadHref(html: string): string {
  const href = /<a href="([^"]+)"[^>]*data-testid="details-download"/.exec(html)?.[1];
  assert.ok(href, "no download link");
  return href;
}

describe("image details", () => {
  it("shows the score and how it was reached", () => {
    const html = render(imageWith(MIXED_REPORT));
    assert.match(html, /data-testid="details-score"[^>]*>Score 33</);
    assert.match(html, /1 of 3 reads succeeded\./);
    assert.match(html, /https:\/\/example\.com/);
  });

  it("shows the image itself at full size", () => {
    const image = imageWith(MIXED_REPORT);
    const html = render(image);
    assert.match(html, new RegExp(`<img src="${api.imageUrl(image)}"`));
  });

  it("is a labelled dialog with a way to close it", () => {
    const html = render(imageWith(MIXED_REPORT));
    const title = /<h2 id="([^"]+)"/.exec(html)?.[1];
    assert.ok(title);
    assert.match(html, new RegExp(`<dialog aria-labelledby="${title}"`));
    assert.match(html, />Close<\/button>/);
  });

  it("names wrong_content and not_found differently", () => {
    const html = render(imageWith(MIXED_REPORT));
    assert.match(cellOf(html, "apple_vision").html, /^Read/);
    assert.equal(cellOf(html, "apple_vision").status, "ok");
    assert.match(cellOf(html, "zxing").html, /^Wrong content/);
    assert.equal(cellOf(html, "zxing").status, "wrong_content");
    assert.match(cellOf(html, "wechat").html, /^Not found/);
    assert.equal(cellOf(html, "wechat").status, "not_found");
  });

  it("gives wrong_content and not_found different styles", () => {
    const html = render(imageWith(MIXED_REPORT));
    const styleOf = (reader: string) =>
      new RegExp(`data-reader="${reader}"[^>]*class="([^"]+)"`).exec(html)?.[1];
    assert.ok(styleOf("zxing"));
    assert.notEqual(styleOf("zxing"), styleOf("wechat"));
  });

  it("shows what was read only for wrong content", () => {
    const html = render(imageWith(MIXED_REPORT));
    assert.match(cellOf(html, "zxing").html, /https:\/\/other\.example/);
    assert.doesNotMatch(cellOf(html, "apple_vision").html, /example/);
    assert.doesNotMatch(cellOf(html, "wechat").html, /read-decoded/);
  });

  it("names the readers in the table head", () => {
    const html = render(imageWith(MIXED_REPORT));
    const head = /<thead>(.*)<\/thead>/.exec(html)?.[1] ?? "";
    assert.deepEqual(
      [...head.matchAll(/<th [^>]*>([^<]+)<\/th>/g)].map((match) => match[1]),
      ["Condition", "Apple Vision", "ZXing", "WeChat", "Passed"],
    );
  });

  it("shows how many reads passed in each condition", () => {
    const html = render(imageWith(MIXED_REPORT));
    assert.match(html, /<td[^>]*>1\/3<\/td><\/tr>/);
  });

  it("links to the download of the image", () => {
    const image = imageWith(MIXED_REPORT);
    assert.equal(downloadHref(render(image)), api.downloadUrl(image));
  });
});

/** Every element of a tree that a component returned, children included. */
function elementsOf(node: ReactNode): ReactElement<Record<string, unknown>>[] {
  if (Array.isArray(node)) {
    return node.flatMap(elementsOf);
  }
  if (typeof node !== "object" || node === null || !("props" in node)) {
    return [];
  }
  const element = node as ReactElement<{ children?: ReactNode }>;
  return [
    element as ReactElement<Record<string, unknown>>,
    ...elementsOf(element.props.children),
  ];
}

describe("opening an image from the gallery", () => {
  function ready(id: string, score: number) {
    const image = { id, score, url: `/api/runs/r/images/${id}/file` } as RunImage;
    return { type: "image_ready", image } as const;
  }

  it("opens the image that was clicked, in score order", () => {
    const gallery = [ready("low", 25), ready("high", 83), ready("mid", 50)].reduce(
      applyJobEvent,
      newGallery(),
    );
    const opened: string[] = [];
    const tree = Gallery({ gallery, onOpen: (image) => opened.push(image.id) });

    const buttons = elementsOf(tree).filter((element) => element.type === "button");
    assert.equal(buttons.length, 3);
    for (const button of buttons) {
      (button.props.onClick as () => void)();
    }

    assert.deepEqual(opened, ["high", "mid", "low"]);
  });

  it("makes each image a real button, with its score", () => {
    const gallery = applyJobEvent(newGallery(), ready("000", 50));
    const html = renderToStaticMarkup(createElement(Gallery, { gallery, onOpen: () => {} }));
    assert.match(html, /<button type="button"[^>]*><img [^>]*alt="Generated image 000"/);
    assert.match(html, /Score 50<\/span><\/button>/);
  });
});

describe("image details on a report of the fake backend", () => {
  const backend = new FakeBackend();
  let baseUrl = "";
  let client: ApiClient = createApiClient("http://unused");

  before(async () => {
    baseUrl = await backend.listen(0);
    client = createApiClient(baseUrl);
  });
  // 11 reads of 24: the fake then alternates wrong content and nothing found.
  beforeEach(() => configure(baseUrl, { successfulReads: [11] }));
  after(async () => {
    await backend.close();
  });

  async function generatedImage(): Promise<RunImage> {
    const { job_id, run_id } = await client.startJob({ ...BODY, count: 1 });
    await collectJob(client, job_id);
    return (await client.getRun(run_id)).images[0];
  }

  it("has one cell for each condition and each reader, in order", async () => {
    const html = render(await generatedImage());
    assert.deepEqual(
      cells(html).map(({ condition, reader }) => [condition, reader]),
      CONDITIONS.flatMap((condition) => READERS.map((reader) => [condition, reader])),
    );
    assert.deepEqual(
      [...html.matchAll(/data-testid="condition-row" data-condition="([^"]+)"/g)].map(
        (match) => match[1],
      ),
      CONDITIONS,
    );
  });

  it("shows the label of each condition", async () => {
    const image = await generatedImage();
    const html = render(image);
    for (const condition of image.report.conditions) {
      assert.ok(html.includes(`>${condition.label}</th>`), condition.label);
    }
  });

  it("shows the status of every read of the report", async () => {
    const image = await generatedImage();
    const expected = image.report.conditions.flatMap((condition) =>
      condition.reads.map((read) => read.status),
    );
    assert.deepEqual(
      cells(render(image)).map((cell) => cell.status),
      expected,
    );
    assert.deepEqual([...new Set(expected)].sort(), ["not_found", "ok", "wrong_content"]);
  });

  it("downloads the original PNG through the link it shows", async () => {
    const image = await generatedImage();
    const href = downloadHref(render(image));
    assert.ok(href.startsWith(`${API_URL}/`));

    const downloaded = await fetch(href.replace(API_URL, baseUrl));
    assert.equal(downloaded.status, 200);
    assert.equal(downloaded.headers.get("content-type"), "image/png");
    assert.equal(
      downloaded.headers.get("content-disposition"),
      `attachment; filename="${image.run_id}-${image.id}.png"`,
    );
    const bytes = Buffer.from(await downloaded.arrayBuffer());

    // The PNG signature, then the width and height of the full-resolution canvas.
    assert.deepEqual([...bytes.subarray(0, 8)], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    assert.equal(bytes.readUInt32BE(16), 736);
    assert.equal(bytes.readUInt32BE(20), 736);

    const shown = await fetch(client.imageUrl(image));
    assert.deepEqual(bytes, Buffer.from(await shown.arrayBuffer()));
  });
});
