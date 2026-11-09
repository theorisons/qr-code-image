import type { Locator, Page, Request } from "@playwright/test";
import { expect } from "@playwright/test";

import type { Run } from "../../lib/api.ts";
import type { FakeOptions } from "../../fake-backend/server.ts";

export const FAKE_PORT = 8766;
export const FAKE_URL = `http://127.0.0.1:${FAKE_PORT}`;
export const FRONTEND_URL = "http://127.0.0.1:3765";

/** Empty the fake backend and open the page, once the form is on it. */
export async function openStudio(page: Page, options: Partial<FakeOptions> = {}): Promise<void> {
  const response = await page.request.post(`${FAKE_URL}/__fake/reset`, { data: options });
  expect(response.ok()).toBe(true);
  await page.goto("/");
  await expect(generateButton(page)).toBeEnabled();
}

/** Let a held job go on, up to and including its next event of type `until`, or to its end. */
export async function release(page: Page, until?: string): Promise<void> {
  const response = await page.request.post(`${FAKE_URL}/__fake/release`, {
    data: until ? { until } : {},
  });
  expect(response.ok()).toBe(true);
}

export function generateButton(page: Page): Locator {
  return page.getByRole("button", { name: "Generate", exact: true });
}

export function cancelButton(page: Page): Locator {
  return page.getByRole("button", { name: "Cancel", exact: true });
}

export function field(page: Page, label: string): Locator {
  return page.getByLabel(label, { exact: true });
}

export function advancedSummary(page: Page): Locator {
  return page.locator("summary", { hasText: "Advanced" });
}

export function progress(page: Page): Locator {
  return page.getByTestId("gallery-progress");
}

export function galleryImages(page: Page): Locator {
  return page.getByTestId("gallery-image");
}

/** Every POST /api/jobs the page sends from now on. */
export function recordJobRequests(page: Page): Request[] {
  const requests: Request[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url() === `${FAKE_URL}/api/jobs`) {
      requests.push(request);
    }
  });
  return requests;
}

export async function startRun(
  page: Page,
  count: number,
  content = "https://example.com",
  prompt = "a quiet forest",
): Promise<void> {
  await field(page, "Content").fill(content);
  await field(page, "Prompt").fill(prompt);
  await field(page, "Number of images").fill(String(count));
  await generateButton(page).click();
}

/** Start a run that is held, and wait until the backend has accepted it. */
export async function startHeldRun(page: Page, count: number): Promise<void> {
  await startRun(page, count);
  await expect(progress(page)).toHaveText("Waiting for the GPU…");
}

/** The grid shows exactly these images, in this order, with these scores. */
export async function expectGallery(page: Page, expected: [id: string, score: number][]): Promise<void> {
  const images = galleryImages(page);
  await expect(images).toHaveText(expected.map(([, score]) => `Score ${score}`));
  await expect
    .poll(() => images.evaluateAll((items) => items.map((item) => item.getAttribute("data-image-id"))))
    .toEqual(expected.map(([id]) => id));
}

export async function listRuns(page: Page): Promise<Run[]> {
  const response = await page.request.get(`${FAKE_URL}/api/runs`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as Run[];
}
