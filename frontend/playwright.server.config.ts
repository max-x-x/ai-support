import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./server-tests",
  workers: 1,
  timeout: 90000,
  expect: { timeout: 15000 },
  outputDir: "../artifacts/deployment/browser",
  reporter: [
    ["list"],
    ["json", { outputFile: "../artifacts/deployment/browser-results.json" }],
  ],
  use: {
    baseURL: "https://support.itc-hub.ru",
    headless: true,
    ignoreHTTPSErrors: false,
    trace: "off",
    screenshot: "off",
    actionTimeout: 15000,
  },
});
