import { defineConfig } from "@playwright/test";

// Runs against the deterministic FakeSource backend (no network). Build the frontend first: npm run build
export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  expect: { toHaveScreenshot: { maxDiffPixelRatio: 0.02 } },
  use: { channel: process.env.PW_CHANNEL ?? "chrome", baseURL: "http://127.0.0.1:8601", viewport: { width: 1440, height: 900 }, colorScheme: "dark", locale: "hu-HU" },
  webServer: {
    command: "../backend/.venv/bin/python ../backend/tests/e2e_server.py 8601",
    url: "http://127.0.0.1:8601/api/health",
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
