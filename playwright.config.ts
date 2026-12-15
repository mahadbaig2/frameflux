import { defineConfig } from "@playwright/test";

export default defineConfig({
  workers: 1, // The MVP permits one active source.
  testDir: "./tests/e2e",
  timeout: 45_000,
  use: {
    baseURL: process.env.FRAMEFLUX_TEST_URL ?? "http://127.0.0.1:3000",
    channel: "chrome",
    headless: true,
    viewport: { width: 1440, height: 900 },
  },
});
