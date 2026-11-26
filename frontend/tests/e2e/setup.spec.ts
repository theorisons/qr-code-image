import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";

import type { FakeOptions } from "../../fake-backend/server.ts";
import {
  FAKE_URL,
  field,
  galleryImages,
  generateButton,
  release,
  startHeldRun,
} from "./helpers.ts";

const status = (page: Page) => page.getByTestId("setup-status");
const bar = (page: Page) => page.getByTestId("setup-bar");
const setupError = (page: Page) => page.getByTestId("setup-error");
const retryButton = (page: Page) => page.getByRole("button", { name: "Try again" });

async function open(page: Page, options: Partial<FakeOptions>): Promise<void> {
  const response = await page.request.post(`${FAKE_URL}/__fake/reset`, { data: options });
  expect(response.ok()).toBe(true);
  await page.goto("/");
}

/** Play the held download up to its next progress, once the page has started it. */
async function releaseFirstProgress(page: Page): Promise<void> {
  await expect
    .poll(async () => {
      const response = await page.request.post(`${FAKE_URL}/__fake/release`, {
        data: { until: "download_progress" },
      });
      return ((await response.json()) as { released: number }).released;
    })
    .toBeGreaterThan(0);
}

async function expectLocked(page: Page): Promise<void> {
  await expect(field(page, "Content")).toBeDisabled();
  await expect(field(page, "Prompt")).toBeDisabled();
  await expect(field(page, "Number of images")).toBeDisabled();
  await expect(generateButton(page)).toBeDisabled();
}

async function expectUnlocked(page: Page): Promise<void> {
  await expect(page.getByTestId("setup")).toBeHidden();
  await expect(field(page, "Content")).toBeEnabled();
  await expect(field(page, "Prompt")).toBeEnabled();
  await expect(field(page, "Number of images")).toBeEnabled();
  await expect(generateButton(page)).toBeEnabled();
}

test.describe("first-run setup", () => {
  test("with models present there is no download and the form is open", async ({ page }) => {
    const setupRequests: string[] = [];
    page.on("request", (request) => {
      if (request.url() === `${FAKE_URL}/api/setup/events`) setupRequests.push(request.url());
    });

    await open(page, {});

    await expectUnlocked(page);
    expect(setupRequests).toHaveLength(0);
  });

  test("the bar progresses with the download and the form unlocks at the end", async ({ page }) => {
    await open(page, { modelsReady: false, hold: true });

    await expect(status(page)).toHaveText("Preparing the download…");
    await expect(bar(page)).not.toHaveAttribute("value");
    await expectLocked(page);

    await releaseFirstProgress(page);
    await expect(status(page)).toHaveText("Downloading the models: 1.0 GB of 4.0 GB (25%)");
    await expect(bar(page)).toHaveAttribute("value", "0.25");
    await expectLocked(page);

    await release(page, "download_progress");
    await expect(status(page)).toHaveText("Downloading the models: 2.0 GB of 4.0 GB (50%)");
    await expect(bar(page)).toHaveAttribute("value", "0.5");

    await release(page, "download_progress");
    await expect(status(page)).toHaveText("Downloading the models: 4.0 GB of 4.0 GB (100%)");
    await expect(bar(page)).toHaveAttribute("value", "1");
    // Every byte has arrived, but only job_done says that the models are usable.
    await expectLocked(page);

    await release(page);
    await expectUnlocked(page);

    await startHeldRun(page, 2);
    await release(page);
    await expect(galleryImages(page)).toHaveCount(2);
  });

  test("a failed download shows its error, stays locked and can be retried", async ({ page }) => {
    await open(page, { modelsReady: false, setupError: "No network", hold: true });

    await releaseFirstProgress(page);
    await expect(bar(page)).toHaveAttribute("value", "0.25");
    await release(page);

    await expect(setupError(page)).toHaveText("The model download stopped: No network");
    await expect(bar(page)).toBeHidden();
    await expectLocked(page);

    await retryButton(page).click();
    await expect(setupError(page)).toBeHidden();
    await expect(status(page)).toHaveText("Preparing the download…");
    await expectLocked(page);

    await releaseFirstProgress(page);
    await expect(bar(page)).toHaveAttribute("value", "0.25");
    await release(page);
    await expectUnlocked(page);
  });

  test("a retry that cannot reach the backend can be retried too", async ({ page }) => {
    await open(page, { modelsReady: false, setupError: "No network" });
    await expect(setupError(page)).toBeVisible();

    await page.route(`${FAKE_URL}/api/setup/events`, (route) => route.abort());
    await retryButton(page).click();
    await expect(setupError(page)).toHaveText(
      "The model download stopped: The connection to the backend was lost.",
    );
    await expectLocked(page);

    await page.unroute(`${FAKE_URL}/api/setup/events`);
    await retryButton(page).click();
    await expectUnlocked(page);
  });

  test("a lost connection shows an error, and a retry joins the running download", async ({ page }) => {
    await open(page, { modelsReady: false, hold: true });
    await releaseFirstProgress(page);
    await expect(bar(page)).toHaveAttribute("value", "0.25");

    const dropped = await page.request.post(`${FAKE_URL}/__fake/drop`);
    expect(dropped.ok()).toBe(true);

    await expect(setupError(page)).toHaveText(
      "The model download stopped: The connection to the backend was lost.",
    );
    await expectLocked(page);

    await retryButton(page).click();
    // The same download, so what it had already reached comes back.
    await expect(bar(page)).toHaveAttribute("value", "0.25");
    await release(page, "download_progress");
    await expect(bar(page)).toHaveAttribute("value", "0.5");

    await release(page);
    await expectUnlocked(page);
  });

  test("the download goes on while History is showing", async ({ page }) => {
    await open(page, { modelsReady: false, hold: true });
    await releaseFirstProgress(page);
    await expect(bar(page)).toHaveAttribute("value", "0.25");

    await page.getByRole("link", { name: "History", exact: true }).click();
    await expect(page.getByTestId("setup")).toBeHidden();
    await release(page);

    await page.getByRole("link", { name: "New run", exact: true }).click();
    await expectUnlocked(page);
  });
});
