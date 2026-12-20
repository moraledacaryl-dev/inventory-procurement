import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["html", { open: "never" }], ["list"]] : "list",
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3300",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    launchOptions: process.env.E2E_CHROMIUM_EXECUTABLE_PATH
      ? { executablePath: process.env.E2E_CHROMIUM_EXECUTABLE_PATH }
      : undefined,
  },
  projects: [
    { name: "desktop-chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile-chromium", use: { ...devices["Pixel 7"] } },
    { name: "desktop-firefox", testMatch: /(?:login-entry|inventory-usability|ingredient-count-setup|package-stocktake-live)\.spec\.ts/, use: { ...devices["Desktop Firefox"], launchOptions: {} } },
    { name: "ipad-webkit", testMatch: /(?:login-entry|login-safety|sidebar-toggle|ingredient-checklist|inventory-workbench|offline-counts|offline-recipes|inventory-usability|ingredient-count-setup|package-stocktake-live)\.spec\.ts/, use: { ...devices["iPad (gen 7)"], browserName: "webkit", launchOptions: {} } },
  ],
});
