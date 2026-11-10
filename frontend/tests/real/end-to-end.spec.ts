import { createHash } from "node:crypto";
import { readdir, readFile } from "node:fs/promises";
import { resolve } from "node:path";

import type { Locator, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";

import type { Run, ScoreReport } from "../../lib/api.ts";
import { field, galleryImages, generateButton, progress } from "../e2e/helpers.ts";

const BACKEND_URL = "http://127.0.0.1:8765";
const OUTPUTS = resolve(import.meta.dirname, "../../../outputs");

const COUNT = 3;
const CONTENT = "https://example.com";
const PROMPT = "a watercolor painting of a forest";
// With this start seed the second image outscores the first, so the page has to re-sort.
const SEED = 571866649;

const FIRST_IMAGE_MS = 240_000;
const NEXT_IMAGE_MS = 180_000;
const IMPROVEMENT_MS = 180_000;

interface StoredImage {
  id: string;
  score: number;
  report: ScoreReport;
}

/** The image JSON files of a run, straight from `outputs/`. */
async function storedImages(runId: string): Promise<Map<string, StoredImage>> {
  const folder = resolve(OUTPUTS, runId);
  const names = (await readdir(folder)).filter((name) => name.endsWith(".json") && name !== "run.json");
  const images = await Promise.all(
    names.map(async (name) => {
      const id = name.replace(/\.json$/, "");
      const stored = JSON.parse(await readFile(resolve(folder, name), "utf8"));
      return { id, score: stored.report.score, report: stored.report } as StoredImage;
    }),
  );
  return new Map(images.map((image) => [image.id, image]));
}

function png(runId: string, imageId: string): string {
  return resolve(OUTPUTS, runId, `${imageId}.png`);
}

function fingerprint(bytes: Buffer): string {
  return createHash("sha256").update(bytes).digest("hex");
}

async function screenImages(page: Page): Promise<{ id: string; text: string }[]> {
  return galleryImages(page).evaluateAll((items) =>
    items.map((item) => ({ id: item.getAttribute("data-image-id") ?? "", text: item.textContent ?? "" })),
  );
}

/** The grid shows `count` images, in the order and with the scores stored in `outputs/`. */
async function expectScreenMatchesOutputs(page: Page, runId: string, count: number): Promise<string[]> {
  const screen = await screenImages(page);
  expect(screen).toHaveLength(count);
  const stored = await storedImages(runId);

  const shown = screen.map(({ id }) => {
    const image = stored.get(id);
    expect(image, `image ${id} is on screen but not in outputs/`).toBeDefined();
    return image as StoredImage;
  });
  expect(screen.map(({ text }) => text)).toEqual(shown.map(({ score }) => `Score ${score}`));

  const sorted = [...shown].sort((a, b) => b.score - a.score || (a.id < b.id ? -1 : 1));
  expect(screen.map(({ id }) => id)).toEqual(sorted.map(({ id }) => id));
  console.log(`On screen: ${shown.map(({ id, score }) => `${id}=${score}`).join(", ")}`);
  return screen.map(({ id }) => id);
}

function tile(page: Page, id: string): Locator {
  return page.locator(`[data-testid="gallery-image"][data-image-id="${id}"]`).getByRole("button");
}

async function expectDetailsMatchReport(dialog: Locator, report: ScoreReport): Promise<void> {
  await expect(dialog.getByTestId("details-score")).toHaveText(`Score ${report.score}`);
  await expect(
    dialog.getByText(`${report.successful_reads} of ${report.total_reads} reads succeeded.`),
  ).toBeVisible();
  await expect(dialog.getByTestId("condition-row")).toHaveCount(report.conditions.length);
  for (const condition of report.conditions) {
    const row = dialog.locator(`[data-testid="condition-row"][data-condition="${condition.name}"]`);
    await expect(row.getByRole("cell").last()).toHaveText(`${condition.passed}/${condition.total}`);
    for (const read of condition.reads) {
      await expect(row.locator(`[data-reader="${read.reader}"]`)).toHaveAttribute("data-status", read.status);
    }
  }
}

test("a real run, from the form to an improved image", async ({ page }) => {
  test.setTimeout(510_000);

  // A missing model would make the page start a download: never from a test.
  const system = await page.request.get(`${BACKEND_URL}/api/system`);
  expect(system.ok()).toBe(true);
  expect((await system.json()).models_ready, "models are missing from models/").toBe(true);

  await page.goto("/");
  await expect(generateButton(page)).toBeEnabled();

  await field(page, "Content").fill(CONTENT);
  await field(page, "Prompt").fill(PROMPT);
  await field(page, "Number of images").fill(String(COUNT));
  await page.locator("summary", { hasText: "Advanced" }).click();
  await field(page, "Seed").fill(String(SEED));

  const accepted = page.waitForResponse(
    (response) => response.request().method() === "POST" && response.url() === `${BACKEND_URL}/api/jobs`,
  );
  await generateButton(page).click();
  const response = await accepted;
  expect(response.ok()).toBe(true);
  const runId: string = (await response.json()).run_id;
  console.log(`Run: ${runId}`);

  // Images arrive about a minute apart, so each one is seen on its own.
  let order: string[] = [];
  for (let arrived = 1; arrived <= COUNT; arrived += 1) {
    await expect(galleryImages(page)).toHaveCount(arrived, {
      timeout: arrived === 1 ? FIRST_IMAGE_MS : NEXT_IMAGE_MS,
    });
    order = await expectScreenMatchesOutputs(page, runId, arrived);
  }
  await expect(progress(page)).toHaveText(`Done: ${COUNT} images.`, { timeout: 30_000 });
  order = await expectScreenMatchesOutputs(page, runId, COUNT);

  // Open one.
  const imageId = order[order.length - 1];
  const original = (await storedImages(runId)).get(imageId) as StoredImage;
  await tile(page, imageId).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expectDetailsMatchReport(dialog, original.report);
  const originalBytes = await readFile(png(runId, imageId));
  await expect
    .poll(() => dialog.getByRole("img").evaluate((image: HTMLImageElement) => image.naturalWidth))
    .toBe(originalBytes.readUInt32BE(16)); // PNG width, in its header

  // Download it: the very file stored in outputs/.
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    dialog.getByTestId("details-download").click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/\.png$/);
  const downloaded = await readFile(await download.path());
  expect(fingerprint(downloaded)).toBe(fingerprint(originalBytes));

  // Improve it.
  const originalJson = await readFile(resolve(OUTPUTS, runId, `${imageId}.json`));
  await dialog.getByRole("button", { name: "Improve", exact: true }).click();
  await expect(dialog.getByTestId("comparison")).toBeVisible({ timeout: IMPROVEMENT_MS });
  await expect(dialog.getByTestId("improve-status")).toHaveText("Improvement finished.");

  const improvedId = `${imageId}-improved`;
  const improved = (await storedImages(runId)).get(improvedId) as StoredImage;
  expect(improved, "the improved image is not in outputs/").toBeDefined();
  const run: Run = await (await page.request.get(`${BACKEND_URL}/api/runs/${runId}`)).json();
  expect(run.images.find(({ id }) => id === improvedId)?.improved_from).toBe(imageId);
  await expect(dialog.getByTestId("comparison-score")).toHaveText([
    `Before: score ${original.score}`,
    `After: score ${improved.score}`,
  ]);
  console.log(`Improved ${imageId}: ${original.score} -> ${improved.score}`);
  expect(fingerprint(await readFile(png(runId, imageId)))).toBe(fingerprint(originalBytes));
  expect(fingerprint(await readFile(resolve(OUTPUTS, runId, `${imageId}.json`)))).toBe(
    fingerprint(originalJson),
  );

  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(dialog).toBeHidden();
  await expect(galleryImages(page)).toHaveCount(COUNT + 1);
  await expectScreenMatchesOutputs(page, runId, COUNT + 1);
});
