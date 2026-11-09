import { defineConfig } from "@playwright/test";

import { FAKE_PORT, FAKE_URL, FRONTEND_URL } from "./tests/e2e/helpers.ts";

// Never reuse a running server: it could be the real app, talking to the real backend.
export default defineConfig({
  testDir: "tests/e2e",
  // The tests share one fake backend, which each of them resets.
  workers: 1,
  fullyParallel: false,
  retries: 0,
  reporter: "list",
  use: { baseURL: FRONTEND_URL, headless: true },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  webServer: [
    {
      command: "npm run fake-backend",
      url: `${FAKE_URL}/__fake/routes`,
      env: { FAKE_BACKEND_PORT: String(FAKE_PORT) },
      reuseExistingServer: false,
    },
    {
      // The dev server compiles the current code, so no stale build can be tested.
      command: "npm run dev",
      url: FRONTEND_URL,
      env: { NEXT_PUBLIC_API_URL: FAKE_URL },
      timeout: 120_000,
      reuseExistingServer: false,
    },
  ],
});
