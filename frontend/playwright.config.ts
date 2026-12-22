import { defineConfig } from "@playwright/test";
import fs from "fs";

// microsoft/playwright (Apache-2.0). Uses a system/headless Chromium via
// PLAYWRIGHT_CHROMIUM_PATH when set, so CI/dev boxes without a Playwright
// browser download still run:  npx playwright install chromium  otherwise.
const exe = process.env.PLAYWRIGHT_CHROMIUM_PATH;
export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  use: {
    baseURL: process.env.UNIQ_BASE_URL || "http://127.0.0.1:3000",
    ...(exe && fs.existsSync(exe)
      ? { launchOptions: { executablePath: exe, args: ["--no-sandbox"] } }
      : {}),
  },
});
