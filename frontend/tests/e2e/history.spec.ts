import type { Page } from "@playwright/test";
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

async function openHistory(page: Page): Promise<void> {
  await page.getByRole("link", { name: "History", exact: true }).click();
}

function runRows(page: Page) {
  return page.getByTestId("history-run");
}

const SEEDED_RUNS = [
  { created_at: "2026-01-05T10:00:00.000000", successfulReads: [6, 12], prompt: "the oldest run" },
  { created_at: "2026-03-05T10:00:00.000000", successfulReads: [6, 24, 12], prompt: "the newest run" },
  { created_at: "2026-02-05T10:00:00.000000", successfulReads: [18], prompt: "the middle run" },
];

test.describe("history", () => {
  test("an empty history shows a clear message", async ({ page }) => {
    await openStudio(page);
    await openHistory(page);

    await expect(page.getByTestId("history-empty")).toHaveText(
      "No past runs yet. Generate some images and they will appear here.",
    );
    await expect(runRows(page)).toHaveCount(0);
  });

  test("runs appear newest first", async ({ page }) => {
    await openStudio(page, { runs: SEEDED_RUNS });
    await openHistory(page);

    await expect(runRows(page)).toHaveCount(3);
    await expect(runRows(page).nth(0)).toContainText("the newest run");
    await expect(runRows(page).nth(0)).toContainText("2026-03-05 10:00, 3 images, best score 100");
    await expect(runRows(page).nth(1)).toContainText("the middle run");
    await expect(runRows(page).nth(1)).toContainText("2026-02-05 10:00, 1 image, best score 75");
    await expect(runRows(page).nth(2)).toContainText("the oldest run");
    await expect(runRows(page).nth(2)).toContainText("2026-01-05 10:00, 2 images, best score 50");
  });

  test("reopening a run shows its images sorted by score", async ({ page }) => {
    // Worst first, in the list and in the run itself, so that the order on the page can only
    // come from the page.
    type Listed = { images: unknown[] };
    const reversed = (run: Listed) => ({ ...run, images: [...run.images].reverse() });
    await page.route(new RegExp(`^${FAKE_URL}/api/runs(/[^/]+)?$`), async (route) => {
      const response = await route.fetch();
      const body = (await response.json()) as Listed[] | Listed;
      await route.fulfill({ response, json: Array.isArray(body) ? body.map(reversed) : reversed(body) });
    });
    await openStudio(page, { runs: SEEDED_RUNS });
    await openHistory(page);

    await runRows(page).filter({ hasText: "the newest run" }).getByRole("link").click();

    await expect(page.getByTestId("history-reopened")).toContainText("the newest run");
    await expect(progress(page)).toHaveText("Done: 3 images.");
    await expectGallery(page, [
      ["001", 100],
      ["002", 50],
      ["000", 25],
    ]);

    await page.getByRole("link", { name: "Back to history" }).click();
    await expect(runRows(page)).toHaveCount(3);
  });

  test("an image of a reopened run opens its details", async ({ page }) => {
    await openStudio(page, { runs: SEEDED_RUNS });
    await openHistory(page);
    await runRows(page).filter({ hasText: "the newest run" }).getByRole("link").click();

    await galleryImages(page).first().getByRole("button").click();

    await expect(page.getByRole("dialog").getByTestId("details-score")).toHaveText("Score 100");
  });

  test("a new run is listed first, and the gallery is still there on return", async ({ page }) => {
    await openStudio(page, { runs: SEEDED_RUNS, successfulReads: [24] });
    await startRun(page, 1, "https://example.org", "a fresh run");
    await expect(progress(page)).toHaveText("Done: 1 image.");

    await openHistory(page);
    await expect(runRows(page)).toHaveCount(4);
    await expect(runRows(page).first()).toContainText("a fresh run");

    await page.getByRole("link", { name: "New run", exact: true }).click();
    await expectGallery(page, [["000", 100]]);
    await expect(page.getByLabel("Content", { exact: true })).toHaveValue("https://example.org");
  });

  test("a cancelled run is listed with the images it kept", async ({ page }) => {
    await openStudio(page, { hold: true, successfulReads: [24] });
    await startHeldRun(page, 2);
    await release(page, "image_ready");
    await expectGallery(page, [["000", 100]]);
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(progress(page)).toHaveText("Cancelled: 1 image kept.");

    await openHistory(page);

    await expect(runRows(page)).toHaveCount(1);
    await expect(runRows(page).first()).toContainText("1 of 2 images");
  });
});
