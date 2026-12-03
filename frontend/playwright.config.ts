import { existsSync } from "node:fs";
import { defineConfig } from "@playwright/test";

const chromium = process.env.PW_CHROMIUM || (existsSync("/opt/pw-browsers/chromium") ? "/opt/pw-browsers/chromium" : undefined);

// E2E tests expect a running frontend + a backend started with `python -m qa.qa_server` (GitHub simulated from local files).
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "off",
    launchOptions: { executablePath: chromium, args: ["--no-sandbox"] },
  },
});
