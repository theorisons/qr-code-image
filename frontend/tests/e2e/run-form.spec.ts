import { expect, test } from "@playwright/test";

import {
  advancedSummary,
  cancelButton,
  FAKE_URL,
  field,
  generateButton,
  galleryImages,
  openStudio,
  progress,
  recordJobRequests,
  release,
  startHeldRun,
  startRun,
} from "./helpers.ts";

const NO_CONTENT = "Enter the content the QR code should hold.";
const NO_PROMPT = "Enter a prompt describing the image.";

test.describe("run form", () => {
  test("empty content and empty prompt block submission with a message", async ({ page }) => {
    await openStudio(page);
    const jobs = recordJobRequests(page);

    await generateButton(page).click();
    await expect(page.getByText(NO_CONTENT)).toBeVisible();
    await expect(page.getByText(NO_PROMPT)).toBeVisible();

    await field(page, "Prompt").fill("a quiet forest");
    await generateButton(page).click();
    await expect(page.getByText(NO_CONTENT)).toBeVisible();
    await expect(page.getByText(NO_PROMPT)).toBeHidden();

    await field(page, "Content").fill("https://example.com");
    await field(page, "Prompt").fill("   ");
    await generateButton(page).click();
    await expect(page.getByText(NO_CONTENT)).toBeHidden();
    await expect(page.getByText(NO_PROMPT)).toBeVisible();

    expect(jobs).toHaveLength(0);
    await expect(progress(page)).toBeHidden();
  });

  test("Advanced is closed by default and its defaults come from the backend", async ({ page }) => {
    // Values the frontend could not have written down itself.
    await page.route(`${FAKE_URL}/api/system`, async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        json: {
          ...(await response.json()),
          defaults: {
            steps: 17,
            guidance_scale: 4.5,
            controlnet_scale: 1.4,
            negative_prompt: "set by the backend",
            ec: "Q",
          },
        },
      });
    });
    await openStudio(page);

    await expect(page.locator("details")).not.toHaveAttribute("open");
    await expect(field(page, "Steps")).toBeHidden();
    await expect(field(page, "Seed")).toBeHidden();

    await advancedSummary(page).click();
    await expect(field(page, "Steps")).toBeVisible();
    await expect(field(page, "Steps")).toHaveValue("17");
    await expect(field(page, "Guidance")).toHaveValue("4.5");
    await expect(field(page, "Negative prompt")).toHaveValue("set by the backend");
    await expect(field(page, "Error correction")).toHaveValue("Q");
    await expect(field(page, "Seed")).toHaveValue("");

    const slider = page.getByLabel(/^QR visibility/);
    await expect(slider).toHaveValue("1.4");
    await expect(slider).toHaveAttribute("min", "1.1");
    await expect(slider).toHaveAttribute("max", "1.5");
    await expect(page.getByText("Discreet", { exact: true })).toBeVisible();
    await expect(page.getByText("Readable", { exact: true })).toBeVisible();
  });

  test("hints that prompts work best in English", async ({ page }) => {
    await openStudio(page);
    await expect(page.getByText("Prompts work best in English.")).toBeVisible();
  });

  test("warns when the content is too long to hide well", async ({ page }) => {
    await openStudio(page);
    const content = field(page, "Content");

    await content.fill("https://example.com");
    await expect(page.getByText(/This content is/)).toBeHidden();

    await content.fill("x".repeat(40));
    await expect(page.getByText(/This content is long \(40 bytes\)/)).toBeVisible();

    await content.fill("x".repeat(70));
    await expect(page.getByText(/too long for error correction H \(70 of 58 bytes\)/)).toBeVisible();
  });

  test("sends the values of the form", async ({ page }) => {
    await openStudio(page, { hold: true });
    const jobs = recordJobRequests(page);

    await advancedSummary(page).click();
    await page.getByLabel(/^QR visibility/).fill("1.45");
    await field(page, "Error correction").selectOption("M");
    await field(page, "Steps").fill("12");
    await field(page, "Guidance").fill("5.5");
    await field(page, "Negative prompt").fill("no text");
    await field(page, "Seed").fill("99");
    await startHeldRun(page, 3);

    expect(jobs).toHaveLength(1);
    expect(jobs[0].postDataJSON()).toEqual({
      content: "https://example.com",
      prompt: "a quiet forest",
      count: 3,
      advanced: {
        steps: 12,
        guidance_scale: 5.5,
        controlnet_scale: 1.45,
        negative_prompt: "no text",
        ec: "M",
        seed: 99,
      },
    });
  });

  test("Generate is off during a run and Cancel only during a run", async ({ page }) => {
    await openStudio(page, { hold: true });
    await expect(cancelButton(page)).toBeDisabled();

    await startHeldRun(page, 1);
    await expect(page.getByRole("button", { name: "Generating…" })).toBeDisabled();
    await expect(cancelButton(page)).toBeEnabled();

    await release(page);
    await expect(generateButton(page)).toBeEnabled();
    await expect(cancelButton(page)).toBeDisabled();
  });

  test("shows why the backend refused a run", async ({ page }) => {
    await openStudio(page);
    await startRun(page, 1, "x".repeat(70));

    await expect(page.getByText(/above the limit of 1024 px/)).toBeVisible();
    await expect(generateButton(page)).toBeEnabled();
    await expect(galleryImages(page)).toHaveCount(0);
  });
});
