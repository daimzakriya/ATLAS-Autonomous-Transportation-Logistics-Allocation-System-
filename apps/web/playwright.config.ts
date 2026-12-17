import { defineConfig, devices } from "@playwright/test";

// Runs against a running stack: `make stack && make seed` (gateway on :8080) or set E2E_BASE_URL.
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080", trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] }, testIgnore: /driver/ },
    { name: "mobile-driver", use: { ...devices["Pixel 7"] }, testMatch: /driver/ },
  ],
});
