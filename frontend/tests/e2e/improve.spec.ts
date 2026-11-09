import type { Locator, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";

import {
  expectGallery,
  FAKE_URL,
  galleryImages,
  openStudio,
  progress,
  release,
  startHeldRun,
  startRun,
} from "./helpers.ts";

// Scores 42 and 46. The fake adds 2 reads to an improved image, so 000 goes from 42 to 50.
const SUCCESSFUL_READS = [10, 11];

function tile(page: Page, id: string): Locator {
  return page.locator(`[data-testid="gallery-image"][data-image-id="${id}"]`).getByRole("button");
}

function improveButton(dialog: Locator): Locator {
  return dialog.getByRole("button", { name: "Improve", exact: true });
}

function cancelImprovement(dialog: Locator): Locator {
  return dialog.getByRole("button", { name: "Cancel", exact: true });
}

function status(dialog: Locator): Locator {
  return dialog.getByTestId("improve-status");
}

/** Run two images to their end, keeping the fake's hold for what comes next. */
async function runTwoImages(page: Page, hold: boolean): Promise<void> {
  await openStudio(page, { hold, successfulReads: SUCCESSFUL_READS });
  if (hold) {
    await startHeldRun(page, 2);
    await release(page);
  } else {
    await startRun(page, 2);
  }
  await expect(progress(page)).toHaveText("Done: 2 images.");
}

async function openImage(page: Page, id: string): Promise<Locator> {
  await tile(page, id).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  return dialog;
}

async function expectComparison(dialog: Locator, before: number, after: number): Promise<void> {
  await expect(dialog.getByTestId("comparison-score")).toHaveText([
    `Before: score ${before}`,
    `After: score ${after}`,
  ]);
}

async function imageWidth(image: Locator): Promise<number> {
  return image.evaluate((element: HTMLImageElement) => element.naturalWidth);
}

test.describe("improve", () => {
  test("the improved image appears and the gallery re-sorts", async ({ page }) => {
    await runTwoImages(page, false);
    await expectGallery(page, [
      ["001", 46],
      ["000", 42],
    ]);

    const dialog = await openImage(page, "000");
    await improveButton(dialog).click();

    await expectGallery(page, [
      ["000-improved", 50],
      ["001", 46],
      ["000", 42],
    ]);
    await expect(status(dialog)).toHaveText("Improvement finished.");
  });

  test("the status line does not count the improved version", async ({ page }) => {
    await runTwoImages(page, false);
    const dialog = await openImage(page, "000");
    await improveButton(dialog).click();
    await expect(status(dialog)).toHaveText("Improvement finished.");

    await dialog.getByRole("button", { name: "Close" }).click();
    await expect(dialog).toBeHidden();

    await expect(galleryImages(page)).toHaveCount(3);
    await expect(progress(page)).toHaveText("Done: 2 images.");
  });

  test("shows the images and the scores before and after", async ({ page }) => {
    await runTwoImages(page, false);
    const dialog = await openImage(page, "000");
    await expect(dialog.getByTestId("comparison")).toHaveCount(0);

    await improveButton(dialog).click();

    await expectComparison(dialog, 42, 50);
    const before = dialog.getByTestId("comparison-before");
    const after = dialog.getByTestId("comparison-after");
    await expect(before).toHaveAttribute("data-image-id", "000");
    await expect(after).toHaveAttribute("data-image-id", "000-improved");
    await expect.poll(() => imageWidth(before.getByRole("img"))).toBe(736);
    await expect.poll(() => imageWidth(after.getByRole("img"))).toBe(736);
    expect(await before.getByRole("img").getAttribute("src")).not.toBe(
      await after.getByRole("img").getAttribute("src"),
    );
    await expect(dialog.getByTestId("details-score")).toHaveText("Score 42");
    await expect(dialog.getByTestId("details-version")).toContainText("original");
  });

  test("shows progress while the improvement runs", async ({ page }) => {
    await runTwoImages(page, true);
    const dialog = await openImage(page, "000");
    await improveButton(dialog).click();

    await expect(status(dialog)).toHaveText("Waiting for the GPU…");
    await expect(improveButton(dialog)).toHaveCount(0);
    const bar = dialog.getByRole("progressbar", { name: "Improvement progress" });
    await expect(bar).toBeVisible();

    await release(page, "progress");
    await expect(status(dialog)).toHaveText("Step 1 of 20.");
    await expect
      .poll(() => bar.evaluate((element: HTMLProgressElement) => element.value))
      .toBeCloseTo(1 / 20, 5);

    await release(page);
    await expect(status(dialog)).toHaveText("Improvement finished.");
    await expect(bar).toBeHidden();
    await expect(cancelImprovement(dialog)).toHaveCount(0);
  });

  test("cancelling keeps the gallery and lets the user try again", async ({ page }) => {
    await runTwoImages(page, true);
    const dialog = await openImage(page, "000");
    await improveButton(dialog).click();
    await release(page, "progress");
    await expect(status(dialog)).toHaveText("Step 1 of 20.");

    await cancelImprovement(dialog).click();

    await expect(status(dialog)).toHaveText(
      "Improvement cancelled. The original image is unchanged.",
    );
    await expect(dialog.getByTestId("comparison")).toHaveCount(0);
    await expectGallery(page, [
      ["001", 46],
      ["000", 42],
    ]);

    await improveButton(dialog).click();
    await release(page);
    await expectComparison(dialog, 42, 50);
  });

  test("a failed improvement says why and leaves the gallery", async ({ page }) => {
    await openStudio(page, {
      successfulReads: SUCCESSFUL_READS,
      improvementError: "The GPU ran out of memory",
    });
    await startRun(page, 2);
    await expect(progress(page)).toHaveText("Done: 2 images.");
    const dialog = await openImage(page, "000");

    await improveButton(dialog).click();

    await expect(dialog.getByRole("alert")).toHaveText("The GPU ran out of memory");
    await expect(dialog.getByTestId("comparison")).toHaveCount(0);
    await expect(improveButton(dialog)).toBeEnabled();
    await expectGallery(page, [
      ["001", 46],
      ["000", 42],
    ]);
  });

  test("a refused improvement shows the message of the backend", async ({ page }) => {
    await runTwoImages(page, false);
    await page.route(`${FAKE_URL}/api/runs/*/images/000/improve`, (route) =>
      route.fulfill({
        status: 400,
        contentType: "application/json",
        headers: { "access-control-allow-origin": "http://127.0.0.1:3765" },
        body: JSON.stringify({ detail: "This image cannot be improved" }),
      }),
    );
    const dialog = await openImage(page, "000");

    await improveButton(dialog).click();

    await expect(dialog.getByRole("alert")).toHaveText("This image cannot be improved");
    await expect(improveButton(dialog)).toBeEnabled();
  });

  test("the details view can close while the improvement goes on", async ({ page }) => {
    await runTwoImages(page, true);
    const dialog = await openImage(page, "000");
    await improveButton(dialog).click();
    await release(page, "progress");
    await expect(status(dialog)).toHaveText("Step 1 of 20.");

    await dialog.getByRole("button", { name: "Close" }).click();
    await expect(dialog).toBeHidden();
    await release(page, "progress");

    await tile(page, "000").click();
    await expect(status(dialog)).toHaveText("Step 2 of 20.");
    await dialog.getByRole("button", { name: "Close" }).click();

    await release(page);
    await expectGallery(page, [
      ["000-improved", 50],
      ["001", 46],
      ["000", 42],
    ]);
  });

  test("only one improvement runs at a time", async ({ page }) => {
    await runTwoImages(page, true);
    let dialog = await openImage(page, "000");
    await improveButton(dialog).click();
    await expect(status(dialog)).toHaveText("Waiting for the GPU…");
    await dialog.getByRole("button", { name: "Close" }).click();

    dialog = await openImage(page, "001");
    await expect(improveButton(dialog)).toBeDisabled();
    await expect(dialog.getByText("Another image is being improved.")).toBeVisible();
    await expect(status(dialog)).toHaveCount(0);

    await release(page);
    await expect(improveButton(dialog)).toBeEnabled();
  });

  test("an image with an improved version shows it and is not improved again", async ({ page }) => {
    await runTwoImages(page, false);
    let dialog = await openImage(page, "000");
    await improveButton(dialog).click();
    await expectComparison(dialog, 42, 50);
    await dialog.getByRole("button", { name: "Close" }).click();
    await expect(dialog).toBeHidden();

    dialog = await openImage(page, "000");
    await expectComparison(dialog, 42, 50);
    await expect(improveButton(dialog)).toHaveCount(0);
    await dialog.getByRole("button", { name: "Close" }).click();

    dialog = await openImage(page, "000-improved");
    await expectComparison(dialog, 42, 50);
    await expect(improveButton(dialog)).toHaveCount(0);
    await expect(dialog.getByTestId("details-score")).toHaveText("Score 50");
    await expect(dialog.getByTestId("details-version")).toContainText("improved");
  });

  test("a past run is improved from the history, and says so after a reload", async ({ page }) => {
    await openStudio(page, {
      runs: [{ created_at: "2026-03-05T10:00:00.000000", successfulReads: [10, 11] }],
    });
    await page.getByRole("button", { name: "History", exact: true }).click();
    const row = page.getByTestId("history-run");
    await row.getByRole("button").click();
    await expect(galleryImages(page)).toHaveCount(2);

    const dialog = await openImage(page, "000");
    await improveButton(dialog).click();
    await expectGallery(page, [
      ["000-improved", 50],
      ["001", 46],
      ["000", 42],
    ]);
    await dialog.getByRole("button", { name: "Close" }).click();

    await page.getByRole("button", { name: "Back to history" }).click();
    await expect(row).toContainText("2 images, best score 50");

    await page.reload();
    await page.getByRole("button", { name: "History", exact: true }).click();
    await expect(row).toContainText("2 images, best score 50");
    await row.getByRole("button").click();
    const reopened = await openImage(page, "000");
    await expectComparison(reopened, 42, 50);
    await expect(improveButton(reopened)).toHaveCount(0);
  });
});
