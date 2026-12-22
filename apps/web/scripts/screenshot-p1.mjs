// P1 screenshot gate: uploads the fixture documents through the real UI (compose stack)
// and captures screenshots of the extraction view and of a review-flagged document's findings.
import { chromium } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const fixtures = path.join(repoRoot, "apps/api/tests/fixtures");
const baseUrl = process.env.WEB_URL ?? "http://localhost:8088";
const outDir = process.env.SHOT_DIR ?? "/var/tmp/opencode/shots";
fs.mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
try {
  await page.goto(baseUrl, { waitUntil: "networkidle" });
  await page.getByText("LedgerLens").first().waitFor({ timeout: 10000 });

  // 1) Main extraction view: upload the clean invoice fixture.
  await page
    .getByTestId("file-input")
    .setInputFiles(path.join(fixtures, "sample_invoice.pdf"));
  await page.getByText("INV-2026-0042").first().waitFor({ timeout: 20000 });
  await page.getByText("Widget A").waitFor({ timeout: 10000 });
  const extractionShot = path.join(outDir, "p1-walking-skeleton.png");
  await page.screenshot({ path: extractionShot, fullPage: true });
  console.log(`screenshot saved: ${extractionShot}`);

  // 2) Review view: upload the incomplete slip -> needs review -> findings panel visible.
  await page
    .getByTestId("file-input")
    .setInputFiles(path.join(fixtures, "incomplete_slip.pdf"));
  await page.getByText("incomplete_slip.pdf").first().waitFor({ timeout: 20000 });
  await page.getByText("MISSING_REQUIRED_FIELD").first().waitFor({ timeout: 20000 });
  await page.getByText("needs review").first().waitFor({ timeout: 10000 });
  const findingsShot = path.join(outDir, "p1-findings.png");
  await page.screenshot({ path: findingsShot, fullPage: true });
  console.log(`screenshot saved: ${findingsShot}`);
} finally {
  await browser.close();
}
