import { expect, test } from "@playwright/test";

import {
  expectGallery,
  generateButton,
  openStudio,
  progress,
  release,
  startHeldRun,
  startRun,
} from "./helpers.ts";

// Scores 25, 100, 50 and 75 in order of arrival: no simple way of adding them keeps the order.
const SUCCESSFUL_READS = [6, 24, 12, 18];

test.describe("live gallery", () => {
  test("images appear one at a time, best score first after each", async ({ page }) => {
    await openStudio(page, { hold: true, successfulReads: SUCCESSFUL_READS });
    await startHeldRun(page, 4);
    await expectGallery(page, []);

    await release(page, "image_ready");
    await expect(progress(page)).toContainText("1 of 4 ready.");
    await expectGallery(page, [["000", 25]]);

    await release(page, "image_ready");
    await expect(progress(page)).toContainText("2 of 4 ready.");
    await expectGallery(page, [
      ["001", 100],
      ["000", 25],
    ]);

    await release(page, "image_ready");
    await expect(progress(page)).toContainText("3 of 4 ready.");
    await expectGallery(page, [
      ["001", 100],
      ["002", 50],
      ["000", 25],
    ]);

    await release(page, "image_ready");
    await expect(progress(page)).toContainText("4 of 4 ready.");
    await expectGallery(page, [
      ["001", 100],
      ["003", 75],
      ["002", 50],
      ["000", 25],
    ]);
    // Every image was there before the end of the job.
    await expect(page.getByRole("button", { name: "Generating…" })).toBeDisabled();

    await release(page);
    await expect(progress(page)).toHaveText("Done: 4 images.");
    await expectGallery(page, [
      ["001", 100],
      ["003", 75],
      ["002", 50],
      ["000", 25],
    ]);
  });

  test("shows progress while a run goes on", async ({ page }) => {
    await openStudio(page, { hold: true, successfulReads: SUCCESSFUL_READS });
    await startHeldRun(page, 2);
    const bar = page.getByRole("progressbar", { name: "Generation progress" });
    await expect(bar).toBeVisible();

    await release(page, "progress");
    await expect(progress(page)).toHaveText("Image 1 of 2, step 1 of 30. 0 of 2 ready.");

    await release(page, "image_ready");
    await expect(progress(page)).toHaveText("Image 2 of 2, step 1 of 30. 1 of 2 ready.");
    // Half the job is 30 steps of 60, and one more step has run.
    await expect
      .poll(() => bar.evaluate((element: HTMLProgressElement) => element.value))
      .toBeCloseTo(31 / 60, 5);

    await release(page);
    await expect(progress(page)).toHaveText("Done: 2 images.");
    await expect(bar).toBeHidden();
  });

  test("cancelling keeps the images already shown", async ({ page }) => {
    await openStudio(page, { hold: true, successfulReads: SUCCESSFUL_READS });
    await startHeldRun(page, 4);
    await release(page, "image_ready");
    await release(page, "image_ready");
    const shown: [string, number][] = [
      ["001", 100],
      ["000", 25],
    ];
    await expectGallery(page, shown);

    await page.getByRole("button", { name: "Cancel", exact: true }).click();

    await expect(progress(page)).toHaveText("Cancelled: 2 images kept.");
    await expectGallery(page, shown);
    await expect(generateButton(page)).toBeEnabled();
  });

  test("a failed run keeps its images and says why", async ({ page }) => {
    await openStudio(page, {
      successfulReads: SUCCESSFUL_READS,
      failAfterImages: 1,
      errorMessage: "The GPU ran out of memory",
    });
    await startRun(page, 2);

    await expect(page.getByText("The GPU ran out of memory")).toBeVisible();
    await expect(progress(page)).toHaveText("Stopped: 1 image kept.");
    await expectGallery(page, [["000", 25]]);
    await expect(generateButton(page)).toBeEnabled();
  });

  test("a new run starts from an empty gallery", async ({ page }) => {
    await openStudio(page, { successfulReads: [24] });
    await startRun(page, 1);
    await expect(progress(page)).toHaveText("Done: 1 image.");
    await expectGallery(page, [["000", 100]]);

    await startRun(page, 1, "https://example.org");
    await expect(progress(page)).toHaveText("Done: 1 image.");
    await expectGallery(page, [["000", 100]]);
  });
});
