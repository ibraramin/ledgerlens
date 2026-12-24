import { defineConfig } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const mode = process.env.PW_MODE === "demo" ? "demo" : "live";
const isDemo = mode === "demo";

const shotsDir = process.env.PW_SHOTS_DIR ?? "/var/tmp/opencode/shots/p6";
process.env.PW_SHOTS_DIR = shotsDir;

const liveUrl = process.env.PW_LIVE_URL ?? "http://127.0.0.1:8088";
const demoUrl = process.env.PW_DEMO_URL ?? "http://127.0.0.1:4173";
// When set (Plan 8), run the demo spec against an already-deployed Pages URL
// instead of starting the local preview server.
const deployedUrl = process.env.PW_DEPLOYED_URL ?? "";

export default defineConfig({
  testDir: "./e2e",
  testMatch: isDemo ? /demo\.spec\.ts$/ : /live\.spec\.ts$/,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [
    ["list"],
    ["html", { outputFolder: "/var/tmp/opencode/p6-playwright-report", open: "never" }],
  ],
  outputDir: "/var/tmp/opencode/p6-playwright-results",
  use: {
    baseURL: deployedUrl || (isDemo ? demoUrl : liveUrl),
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    viewport: { width: 1440, height: 1000 },
    actionTimeout: 15_000,
    navigationTimeout: 45_000,
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  webServer: isDemo && !deployedUrl
    ? {
        // VITE_DEMO=true makes vite.config.ts serve dist-demo on port 4173.
        // Bind explicitly to 127.0.0.1 so Playwright's URL probe matches (vite
        // otherwise binds "localhost", which can resolve to ::1 only).
        command: "npm run preview:demo -- --host 127.0.0.1",
        cwd: here,
        url: demoUrl,
        reuseExistingServer: false,
        timeout: 60_000,
        stdout: "pipe",
        stderr: "pipe",
      }
    : undefined,
});
