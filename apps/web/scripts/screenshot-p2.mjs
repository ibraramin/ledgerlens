// P2 screenshot gate: uploads non-PDF fixtures through the real UI (compose stack) and
// captures the ingestion/extraction view for the screenshot evidence ledger.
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
const page = await browser.newPage({ viewport: { width: 1440, height: 1040 } });
try {
  await page.goto(baseUrl, { waitUntil: "networkidle" });
  await page.getByText("LedgerLens").first().waitFor({ timeout: 10000 });

  // 1) Spreadsheet upload: 2-sheet XLSX -> extraction with line items.
  await page
    .getByTestId("file-input")
    .setInputFiles(path.join(fixtures, "invoice_two_sheet.xlsx"));
  await page.getByText("Northwind Traders Ltd").first().waitFor({ timeout: 30000 });
  const sheetShot = path.join(outDir, "p2-sheet-extraction.png");
  await page.screenshot({ path: sheetShot, fullPage: true });
  console.log(`screenshot saved: ${sheetShot}`);

  // 2) OCR image upload + multi-record CSV; select the scanned image first.
  await page
    .getByTestId("file-input")
    .setInputFiles([
      path.join(fixtures, "scanned_invoice.jpg"),
      path.join(fixtures, "flat_invoices.csv"),
    ]);
  await page.getByText("scanned_invoice.jpg").first().waitFor({ timeout: 30000 });
  await page.getByText("scanned_invoice.jpg").first().click();
  await page.getByText("ACME SUPPLIES LTD").first().waitFor({ timeout: 30000 });
  await page.getByText("OCR (1 page)").first().waitFor({ timeout: 10000 });
  const ocrShot = path.join(outDir, "p2-ocr-extraction.png");
  await page.screenshot({ path: ocrShot, fullPage: true });
  console.log(`screenshot saved: ${ocrShot}`);

  // 3) Multi-record CSV: shows "3 records" indicator.
  await page.getByText("flat_invoices.csv").first().waitFor({ timeout: 30000 });
  await page.getByText("flat_invoices.csv").first().click();
  await page.getByText("3 records").first().waitFor({ timeout: 20000 });
  const multiShot = path.join(outDir, "p2-multi-record.png");
  await page.screenshot({ path: multiShot, fullPage: true });
  console.log(`screenshot saved: ${multiShot}`);
} finally {
  await browser.close();
}
