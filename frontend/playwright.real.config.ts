import { resolve } from "node:path";

import { defineConfig } from "@playwright/test";

const ROOT = resolve(import.meta.dirname, "..");
const BACKEND_URL = "http://127.0.0.1:8765";
const FRONTEND_URL = "http://127.0.0.1:3765";

// The real interface on the real backend and GPU. `backend/tests/test_end_to_end.py`
// runs it as a `gpu` test. Never reuse a running server: it could hold the GPU or old code.
export default defineConfig({
  testDir: "tests/real",
  workers: 1,
  fullyParallel: false,
  retries: 0,
  // Ends the run, and its two servers, before a 10-minute command limit.
  globalTimeout: 540_000,
  reporter: "list",
  use: { baseURL: FRONTEND_URL, headless: true },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  webServer: [
    {
      // The command `./qr start` uses for the backend.
      command: `"${ROOT}/.venv/bin/python" -P -m qrimage.api`,
      cwd: ROOT,
      url: `${BACKEND_URL}/api/system`,
      env: { HF_HUB_DISABLE_TELEMETRY: "1" },
      timeout: 120_000,
      reuseExistingServer: false,
    },
    {
      // The dev server compiles the current code, so no stale build can be tested.
      command: "npm run dev",
      url: FRONTEND_URL,
      env: { NEXT_PUBLIC_API_URL: BACKEND_URL },
      timeout: 120_000,
      reuseExistingServer: false,
    },
  ],
});
