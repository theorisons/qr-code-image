import { readFile } from "node:fs/promises";

import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";

import type { ReadStatus } from "../../lib/api.ts";
import { FAKE_URL, galleryImages, listRuns, openStudio, progress, startRun } from "./helpers.ts";

const STATUS_LABELS: Record<ReadStatus, string> = {
  ok: "Read",
  wrong_content: "Wrong content",
  not_found: "Not found",
};

/** Run one image with 10 reads out of 24, and open it. */
async function openOneImage(page: Page) {
  await openStudio(page, { successfulReads: [10] });
  await startRun(page, 1);
  await expect(progress(page)).toHaveText("Done: 1 image.");
  await galleryImages(page).first().getByRole("button").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  return dialog;
}

test.describe("image details", () => {
  test("shows the score and the full-size image", async ({ page }) => {
    const dialog = await openOneImage(page);

    await expect(dialog.getByTestId("details-score")).toHaveText("Score 42");
    await expect(dialog.getByText("10 of 24 reads succeeded.")).toBeVisible();
    await expect
      .poll(() => dialog.getByRole("img").evaluate((image: HTMLImageElement) => image.naturalWidth))
      .toBe(736);
  });

  test("the table shows each condition and reader", async ({ page }) => {
    const dialog = await openOneImage(page);
    const [run] = await listRuns(page);
    const { report } = run.images[0];

    await expect(dialog.getByRole("columnheader")).toHaveText([
      "Condition",
      "Apple Vision",
      "ZXing",
      "WeChat",
      "Passed",
    ]);
    await expect(dialog.getByTestId("condition-row")).toHaveCount(8);
    await expect(dialog.getByTestId("read-cell")).toHaveCount(24);

    for (const condition of report.conditions) {
      const row = dialog.locator(`[data-testid="condition-row"][data-condition="${condition.name}"]`);
      await expect(row.getByRole("rowheader")).toHaveText(condition.label);
      await expect(row.getByRole("cell").last()).toHaveText(`${condition.passed}/${condition.total}`);
      for (const read of condition.reads) {
        const cell = row.locator(`[data-reader="${read.reader}"]`);
        await expect(cell).toHaveAttribute("data-status", read.status);
        await expect(cell).toContainText(STATUS_LABELS[read.status]);
      }
    }
  });

  test("wrong_content is distinct from not_found", async ({ page }) => {
    const dialog = await openOneImage(page);
    const cell = (status: ReadStatus) => dialog.locator(`[data-testid="read-cell"][data-status="${status}"]`);

    // Reads 11 to 24 fail, in turn not found and wrong content.
    await expect(cell("ok")).toHaveCount(10);
    await expect(cell("wrong_content")).toHaveCount(7);
    await expect(cell("not_found")).toHaveCount(7);

    const wrong = cell("wrong_content").first();
    const missing = cell("not_found").first();
    await expect(wrong).toHaveText("Wrong contenthttps://other.example");
    await expect(missing).toHaveText("Not found");
    await expect(missing.getByTestId("read-decoded")).toHaveCount(0);

    const background = (element: Element) => getComputedStyle(element).backgroundColor;
    expect(await wrong.evaluate(background)).not.toBe(await missing.evaluate(background));
  });

  test("the download is the original PNG", async ({ page }) => {
    const dialog = await openOneImage(page);
    const [run] = await listRuns(page);
    const image = run.images[0];

    const waiting = page.waitForEvent("download");
    await dialog.getByTestId("details-download").click();
    const download = await waiting;

    expect(download.suggestedFilename()).toBe(`${run.id}-${image.id}.png`);
    const saved = await readFile(await download.path());
    const original = await (await page.request.get(`${FAKE_URL}${image.url}`)).body();
    expect(saved.subarray(0, 8)).toEqual(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]));
    expect(saved.readUInt32BE(16)).toBe(736);
    expect(saved.readUInt32BE(20)).toBe(736);
    expect(Buffer.compare(saved, original)).toBe(0);
  });

  test("closes with the button, the Escape key and the backdrop", async ({ page }) => {
    const dialog = await openOneImage(page);
    const reopen = async () => {
      await galleryImages(page).first().getByRole("button").click();
      await expect(dialog).toBeVisible();
    };

    await dialog.getByRole("button", { name: "Close" }).click();
    await expect(dialog).toBeHidden();

    await reopen();
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();

    await reopen();
    await page.mouse.click(5, 5);
    await expect(dialog).toBeHidden();
  });
});
