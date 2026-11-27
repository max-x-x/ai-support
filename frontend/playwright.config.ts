import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  workers: 1,
  fullyParallel: false,
  timeout: 120000,
  expect: { timeout: 15000 },
  outputDir: "../artifacts/browser",
  reporter: [
    ["list"],
    ["json", { outputFile: "../artifacts/browser-results.json" }],
  ],
  use: {
    baseURL: "http://127.0.0.1:21880",
    browserName: "chromium",
    headless: true,
    trace: "off",
    screenshot: "off",
    actionTimeout: 15000,
  },
});
