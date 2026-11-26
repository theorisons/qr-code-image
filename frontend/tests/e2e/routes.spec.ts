import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";

import type { FakeOptions } from "../../fake-backend/server.ts";
import {
  cancelButton,
  expectGallery,
  FAKE_URL,
  field,
  FRONTEND_URL,
  galleryImages,
  listRuns,
  openStudio,
  progress,
  release,
  startHeldRun,
} from "./helpers.ts";

const SEEDED_RUNS = [
  { created_at: "2026-01-05T10:00:00.000000", successfulReads: [6, 12], prompt: "the older run" },
  { created_at: "2026-03-05T10:00:00.000000", successfulReads: [6, 24, 12], prompt: "the newer run" },
];

/** Empty the fake backend and seed it, without opening any page. Returns the runs, newest first. */
async function seed(page: Page, options: Partial<FakeOptions> = { runs: SEEDED_RUNS }) {
  const response = await page.request.post(`${FAKE_URL}/__fake/reset`, { data: options });
  expect(response.ok()).toBe(true);
  return listRuns(page);
}

const url = (path: string) => `${FRONTEND_URL}${path}`;
const dialog = (page: Page) => page.getByRole("dialog");
const runRows = (page: Page) => page.getByTestId("history-run");
const reopened = (page: Page) => page.getByTestId("history-reopened");
const notFound = (page: Page) => page.getByTestId("not-found");
const navLink = (page: Page, name: string) => page.getByRole("link", { name, exact: true });

async function expectCurrentView(page: Page, current: "New run" | "History"): Promise<void> {
  const other = current === "History" ? "New run" : "History";
  await expect(navLink(page, current)).toHaveAttribute("aria-current", "page");
  await expect(navLink(page, other)).not.toHaveAttribute("aria-current");
}

test.describe("routes", () => {
  test("/history loads directly with the list of runs", async ({ page }) => {
    await seed(page);
    await page.goto("/history");

    await expect(runRows(page)).toHaveCount(2);
    await expect(runRows(page).first()).toContainText("the newer run");
    await expectCurrentView(page, "History");
    await expect(field(page, "Content")).toBeHidden();
  });

  test("/history/<run> loads directly with the run and its images", async ({ page }) => {
    const [newer] = await seed(page);
    await page.goto(`/history/${newer.id}`);

    await expect(reopened(page)).toHaveAttribute("data-run-id", newer.id);
    await expect(reopened(page)).toContainText("the newer run");
    await expect(progress(page)).toHaveText("Done: 3 images.");
    await expectGallery(page, [
      ["001", 100],
      ["002", 50],
      ["000", 25],
    ]);
    await expect(dialog(page)).toHaveCount(0);
    await expectCurrentView(page, "History");
  });

  test("/history/<run>/<image> loads directly with the image open, and closes to the run", async ({
    page,
  }) => {
    const [newer] = await seed(page);
    await page.goto(`/history/${newer.id}/002`);

    await expect(dialog(page)).toBeVisible();
    await expect(dialog(page).getByTestId("details-score")).toHaveText("Score 50");
    await expect(reopened(page)).toHaveAttribute("data-run-id", newer.id);

    await page.reload();
    await expect(dialog(page).getByTestId("details-score")).toHaveText("Score 50");

    await dialog(page).getByRole("button", { name: "Close" }).click();
    await expect(dialog(page)).toBeHidden();
    await expect(page).toHaveURL(url(`/history/${newer.id}`));
    await expect(galleryImages(page)).toHaveCount(3);
    await expectCurrentView(page, "History");
  });

  test("the URL follows an image as it opens and closes, back and forward", async ({ page }) => {
    const [newer] = await seed(page);
    await page.goto(`/history/${newer.id}`);

    await galleryImages(page).first().getByRole("button").click();
    await expect(page).toHaveURL(url(`/history/${newer.id}/001`));
    await expect(dialog(page).getByTestId("details-score")).toHaveText("Score 100");

    await page.keyboard.press("Escape");
    await expect(dialog(page)).toBeHidden();
    await expect(page).toHaveURL(url(`/history/${newer.id}`));

    await page.goBack();
    await expect(page).toHaveURL(url(`/history/${newer.id}/001`));
    await expect(dialog(page).getByTestId("details-score")).toHaveText("Score 100");

    await page.goBack();
    await expect(page).toHaveURL(url(`/history/${newer.id}`));
    await expect(dialog(page)).toHaveCount(0);
    await expect(galleryImages(page)).toHaveCount(3);

    await page.goForward();
    await expect(page).toHaveURL(url(`/history/${newer.id}/001`));
    await expect(dialog(page).getByTestId("details-score")).toHaveText("Score 100");

    // Another image of the run, through the backdrop and the next tile.
    await page.mouse.click(5, 5);
    await expect(page).toHaveURL(url(`/history/${newer.id}`));
    await galleryImages(page).nth(2).getByRole("button").click();
    await expect(page).toHaveURL(url(`/history/${newer.id}/000`));
    await expect(dialog(page).getByTestId("details-score")).toHaveText("Score 25");
  });

  test("the views follow the browser's back and forward buttons", async ({ page }) => {
    const [newer] = await seed(page);
    await page.goto("/");
    await expectCurrentView(page, "New run");

    await navLink(page, "History").click();
    await expect(page).toHaveURL(url("/history"));
    await expectCurrentView(page, "History");
    await runRows(page).filter({ hasText: "the newer run" }).getByRole("link").click();
    await expect(page).toHaveURL(url(`/history/${newer.id}`));
    await expect(reopened(page)).toBeVisible();

    await page.goBack();
    await expect(page).toHaveURL(url("/history"));
    await expect(runRows(page)).toHaveCount(2);

    await page.goBack();
    await expect(page).toHaveURL(url("/"));
    await expect(field(page, "Content")).toBeVisible();
    await expect(runRows(page)).toHaveCount(0);
    await expectCurrentView(page, "New run");

    await page.goForward();
    await expect(page).toHaveURL(url("/history"));
    await expect(runRows(page)).toHaveCount(2);
    await page.goForward();
    await expect(reopened(page)).toHaveAttribute("data-run-id", newer.id);
  });

  test("an unknown run says it was not found, with a link back to the history", async ({ page }) => {
    await seed(page);
    await page.goto("/history/20200101-000000-000000");

    await expect(notFound(page)).toContainText("Run 20200101-000000-000000 was not found.");
    await expect(reopened(page)).toHaveCount(0);

    await notFound(page).getByRole("link", { name: "Back to history" }).click();
    await expect(page).toHaveURL(url("/history"));
    await expect(runRows(page)).toHaveCount(2);
  });

  test("a malformed run id says it was not found", async ({ page }) => {
    await seed(page);
    await page.goto("/history/not-a-run");

    await expect(notFound(page)).toContainText("Run not-a-run was not found.");
    await expect(notFound(page).getByRole("link", { name: "Back to history" })).toHaveAttribute(
      "href",
      "/history",
    );
  });

  test("an unknown image of a run says it was not found", async ({ page }) => {
    const [newer] = await seed(page);
    await page.goto(`/history/${newer.id}/099`);

    await expect(notFound(page)).toContainText(`Image 099 of run ${newer.id} was not found.`);
    await expect(dialog(page)).toHaveCount(0);
    await expect(notFound(page).getByRole("link", { name: "Back to history" })).toHaveAttribute(
      "href",
      "/history",
    );
  });

  test("a running job, its gallery and its form survive a trip through the history", async ({ page }) => {
    await openStudio(page, { hold: true, successfulReads: [24, 12] });
    await startHeldRun(page, 2);
    await release(page, "image_ready");
    await expectGallery(page, [["000", 100]]);
    const [running] = await listRuns(page);

    // There and back with the links.
    await navLink(page, "History").click();
    await expect(page).toHaveURL(url("/history"));
    await expect(runRows(page)).toHaveCount(1);
    await expect(galleryImages(page)).toHaveCount(0);
    await runRows(page).first().getByRole("link").click();
    await expect(reopened(page)).toHaveAttribute("data-run-id", running.id);
    await navLink(page, "New run").click();
    await expect(page).toHaveURL(url("/"));
    await expectGallery(page, [["000", 100]]);
    await expect(cancelButton(page)).toBeEnabled();
    await expect(field(page, "Content")).toHaveValue("https://example.com");
    await expect(field(page, "Prompt")).toHaveValue("a quiet forest");

    // There and back with the browser, while the job goes on.
    await navLink(page, "History").click();
    await expect(runRows(page)).toHaveCount(1);
    await release(page, "image_ready");
    await page.goBack();
    await expect(page).toHaveURL(url("/"));
    await expectGallery(page, [
      ["000", 100],
      ["001", 50],
    ]);

    await release(page);
    await expect(progress(page)).toHaveText("Done: 2 images.");
    await expect(field(page, "Number of images")).toHaveValue("2");
  });

  test("an image of the live gallery opens on its own URL, and the job goes on", async ({ page }) => {
    await openStudio(page, { hold: true, successfulReads: [24, 12] });
    await startHeldRun(page, 2);
    await release(page, "image_ready");
    await expectGallery(page, [["000", 100]]);
    const [running] = await listRuns(page);

    await galleryImages(page).first().getByRole("button").click();
    await expect(page).toHaveURL(url(`/history/${running.id}/000`));
    await expect(dialog(page).getByTestId("details-score")).toHaveText("Score 100");

    await dialog(page).getByRole("button", { name: "Close" }).click();
    await expect(page).toHaveURL(url(`/history/${running.id}`));
    await expect(reopened(page)).toHaveAttribute("data-run-id", running.id);
    await expectCurrentView(page, "History");

    await release(page);
    await navLink(page, "New run").click();
    await expect(progress(page)).toHaveText("Done: 2 images.");
    await expectGallery(page, [
      ["000", 100],
      ["001", 50],
    ]);
  });
});
