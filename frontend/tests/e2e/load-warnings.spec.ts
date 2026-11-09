import type { Locator, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";

import { advancedSummary, FAKE_URL, field, generateButton, openStudio, recordJobRequests } from "./helpers.ts";

function estimate(page: Page): Locator {
  return page.getByTestId("run-estimate");
}

function warnings(page: Page): Locator {
  return page.getByTestId("load-warning");
}

/** Make the backend describe another Mac. */
async function pretendMac(page: Page, machine: object): Promise<void> {
  await page.route(`${FAKE_URL}/api/system`, async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), ...machine } });
  });
}

const SMALL_MAC = {
  ram_gib: 16,
  preset: { name: "16 GB", min_ram_gib: 16, precision: "float16", mps_memory_fraction: 0.9 },
  seconds_per_image: 75.2,
};

test.describe("load warnings", () => {
  test("the estimate updates with the count and the steps", async ({ page }) => {
    await openStudio(page);
    // 2 images at the fake's 88.8 s and 30 steps.
    await expect(estimate(page)).toHaveText("Estimated generation time: about 3 min");

    await field(page, "Number of images").fill("4");
    await expect(estimate(page)).toHaveText("Estimated generation time: about 6 min");

    await advancedSummary(page).click();
    await field(page, "Steps").fill("60");
    await expect(estimate(page)).toHaveText("Estimated generation time: about 11 min 50 s");

    await field(page, "Steps").fill("15");
    await expect(estimate(page)).toHaveText("Estimated generation time: about 3 min");

    await field(page, "Steps").fill("");
    await expect(estimate(page)).toBeHidden();
    await field(page, "Steps").fill("30");
    await field(page, "Number of images").fill("0");
    await expect(estimate(page)).toBeHidden();
  });

  test("the estimate uses the time the backend measured", async ({ page }) => {
    await pretendMac(page, { seconds_per_image: 30 });
    await openStudio(page);
    await expect(estimate(page)).toHaveText("Estimated generation time: about 1 min");
  });

  test("a warning appears above the count threshold and goes away below it", async ({ page }) => {
    await openStudio(page);
    await expect(warnings(page)).toHaveCount(0);

    await field(page, "Number of images").fill("8");
    await expect(warnings(page)).toHaveCount(0);

    await field(page, "Number of images").fill("9");
    await expect(warnings(page)).toHaveCount(1);
    await expect(warnings(page)).toContainText("9 images is a large batch");

    await field(page, "Number of images").fill("8");
    await expect(warnings(page)).toHaveCount(0);
  });

  test("a warning appears above the steps threshold", async ({ page }) => {
    await openStudio(page);
    await advancedSummary(page).click();

    await field(page, "Steps").fill("50");
    await expect(warnings(page)).toHaveCount(0);

    await field(page, "Steps").fill("51");
    await expect(warnings(page)).toHaveCount(1);
    await expect(warnings(page)).toContainText("51 steps is a lot");
  });

  test("the low RAM preset warns from the start, with its own measured time", async ({ page }) => {
    await pretendMac(page, SMALL_MAC);
    await openStudio(page);

    await expect(warnings(page)).toHaveCount(1);
    await expect(warnings(page)).toContainText("This Mac has 16 GB of RAM");
    await expect(estimate(page)).toHaveText("Estimated generation time: about 2 min 30 s");

    await field(page, "Number of images").fill("9");
    await expect(warnings(page)).toHaveCount(2);
  });

  test("a warning does not stop a run", async ({ page }) => {
    await openStudio(page);
    const jobs = recordJobRequests(page);
    await field(page, "Content").fill("https://example.com");
    await field(page, "Prompt").fill("a quiet forest");
    await field(page, "Number of images").fill("9");
    await expect(warnings(page)).toHaveCount(1);

    await generateButton(page).click();

    await expect.poll(() => jobs.length).toBe(1);
  });
});
