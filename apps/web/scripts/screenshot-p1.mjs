// P1 screenshot gate: uploads the fixture through the real UI (compose stack) and
// captures a full-page screenshot to /var/tmp/opencode/shots/p1-walking-skeleton.png
import { chromium } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const fixture = path.join(repoRoot, "apps/api/tests/fixtures/sample_invoice.pdf");
const baseUrl = process.env.WEB_URL ?? "http://localhost:8088";
const outPath = process.env.SHOT_PATH ?? "/var/tmp/opencode/shots/p1-walking-skeleton.png";
fs.mkdirSync(path.dirname(outPath), { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
try {
  await page.goto(baseUrl, { waitUntil: "networkidle" });
  await page.getByText("LedgerLens").first().waitFor({ timeout: 10000 });
  await page.getByTestId("file-input").setInputFiles(fixture);
  await page.getByText("INV-2026-0042").first().waitFor({ timeout: 20000 });
  await page.getByText("Widget A").waitFor({ timeout: 10000 });
  await page.screenshot({ path: outPath, fullPage: true });
  console.log(`screenshot saved: ${outPath}`);
} finally {
  await browser.close();
}
