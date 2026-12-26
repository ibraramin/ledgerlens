import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  attachDiagnostics,
  expectCleanDiagnostics,
  expectImageLoaded,
  expectToast,
  scrollLocatorToTop,
  scrollToTop,
  shot,
  shotExpanded,
} from "./helpers";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES = path.resolve(HERE, "../../api/tests/fixtures");
const SNAPSHOT_PATH = path.resolve(HERE, "../public/demo/snapshot.json");

interface SnapshotDoc {
  id: string;
  filename: string;
  status: string;
  needs_review: boolean;
}
interface DemoSnapshotShape {
  documents: SnapshotDoc[];
  jobs: unknown[];
  reconciliations: unknown[];
  stats_overview: { needs_review: number };
}

const snapshot = JSON.parse(readFileSync(SNAPSHOT_PATH, "utf8")) as DemoSnapshotShape;
const sampleDoc = snapshot.documents.find((doc) => doc.filename === "sample_invoice.pdf");
const incompleteDoc = snapshot.documents.find((doc) => doc.filename === "incomplete_slip.pdf");
if (!sampleDoc || !incompleteDoc) {
  throw new Error("Snapshot is missing sample_invoice.pdf or incomplete_slip.pdf");
}

async function expectDemoBanner(page: Page): Promise<void> {
  const banner = page.locator('[role="note"][aria-label="Demo mode"]');
  await expect(banner).toBeVisible();
  await expect(banner).toContainText("Demo data");
  await expect(banner).toContainText("no live invoices are processed");
  await expect(banner).toContainText("DEMO");
}

test("demo snapshot: static build end-to-end journey", async ({ page }) => {
  test.setTimeout(150_000);
  const diag = attachDiagnostics(page);

  await test.step("login with the prefilled demo credentials", async () => {
    await page.goto("./");
    await expect(page).toHaveURL(/#\/login$/);
    await expect(page.getByLabel("Work email")).toHaveValue("demo@ledgerlens.local");
    await expect(page.getByLabel("Password", { exact: true })).toHaveValue("demo");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/#\/$/);
    await expect(page.getByTestId("dashboard-page")).toBeVisible();
  });

  await test.step("dashboard: demo banner, Healthy status, snapshot KPIs, screenshot", async () => {
    await expectDemoBanner(page);
    const systemStatus = page.getByTestId("dashboard-system-status");
    await expect(systemStatus).toContainText("Healthy");
    await expect(systemStatus).toContainText("Ready");
    await expect(systemStatus).not.toContainText(/unavailable|not ready/i);
    await expect(page.getByTestId("kpi-total-documents")).toContainText(
      String(snapshot.documents.length),
    );
    const needsReview = page.getByTestId("kpi-needs-review");
    await expect(needsReview).toContainText(String(snapshot.stats_overview.needs_review));
    await expect(needsReview).toContainText("4 documents waiting for review");
    await expect(needsReview).toContainText("1 document failed or unprocessed");
    await expect(page.getByTestId("dashboard-recent-documents")).toBeVisible();
    await shotExpanded(page, "demo-01-dashboard");
  });

  await test.step("documents: 10 rows, 1 failed, 4 needs review; open sample invoice", async () => {
    await page.goto("./#/documents");
    await expect(page.getByTestId("documents-page")).toBeVisible();
    await expectDemoBanner(page);
    expect(snapshot.documents).toHaveLength(10);
    expect(snapshot.documents.filter((doc) => doc.status === "failed")).toHaveLength(1);
    expect(snapshot.documents.filter((doc) => doc.needs_review)).toHaveLength(4);

    const rows = page.getByTestId("documents-row");
    await expect(rows).toHaveCount(10);
    await expect(rows.filter({ hasText: "Needs review" })).toHaveCount(4);
    await expect(rows.filter({ hasText: "truncated.pdf" })).toContainText("Failed");
    await rows.filter({ hasText: "sample_invoice.pdf" }).getByRole("link").first().click();
    await expect(page).toHaveURL(new RegExp(`#/documents/${sampleDoc.id}`));
  });

  await test.step("detail: viewer, evidence highlight, local correction survives reload", async () => {
    await expect(page.getByTestId("document-detail-page")).toBeVisible();
    await expectDemoBanner(page);
    await expect(page.getByTestId("extraction-panel")).toBeVisible();
    await expect(page.getByText("INV-2026-0042").first()).toBeVisible();
    await expect(
        page.locator('[data-testid="line-items-editor"] input').first(),
      ).toHaveValue("Widget A");

    const viewer = page.getByTestId("document-viewer");
    await expect(viewer).toBeVisible();
    const canvas = viewer.locator("canvas");
    await expect(canvas).toBeVisible({ timeout: 30_000 });
    await expect
      .poll(
        async () =>
          canvas.evaluate((node: HTMLCanvasElement) => node.width > 0 && node.height > 0),
        { timeout: 30_000 },
      )
      .toBe(true);

    await page.getByTestId("source-total").click();
    await expect(page).toHaveURL(/field=total/);
    await expect(page.getByTestId("bbox-overlay")).toBeVisible();
    await expect(page.getByTestId("bbox-box").first()).toBeVisible();

    const customer = page.locator('[data-testid="field-customer_name"] input');
    await expect(customer).toHaveValue("Globex Corporation");
    await customer.fill("Globex Corporation (demo check)");
    await page.getByTestId("save-reason").fill("Demo E2E check");
    await page.getByTestId("save-correction").click();
    await expectToast(page, "Correction saved");
    await expect(customer).toHaveValue("Globex Corporation (demo check)");

    // Hash deep-link reload keeps route + localStorage-backed demo state.
    await page.reload();
    await expect(page.getByTestId("document-detail-page")).toBeVisible();
    await expectDemoBanner(page);
    await expect(page.getByTestId("extraction-panel")).toBeVisible();
    await expect(page.locator('[data-testid="field-customer_name"] input')).toHaveValue(
      "Globex Corporation (demo check)",
    );
    // Re-activate total after reload, then capture from the top once the
    // evidence overlay has painted (the box must be visible in the PNG).
    await page.getByTestId("source-total").click();
    await expect(page).toHaveURL(/field=total/);
    await expect(page.getByTestId("bbox-overlay")).toBeVisible();
    await expect(page.getByTestId("bbox-box").first()).toBeVisible();
    // Park the pointer on the topbar before scrolling: otherwise scrolling under
    // the cursor fires a field wrapper's onMouseEnter and switches activeField.
    await page.mouse.move(720, 24);
    await scrollToTop(page);
    await expect(page).toHaveURL(/field=total/);
    await expect(page.getByTestId("bbox-overlay")).toBeVisible();
    await expect(page.getByTestId("bbox-box").first()).toBeVisible();
    await page.waitForTimeout(500);
    await shot(page, "demo-02-detail");
  });

  await test.step("review queue: list + populated preview with source thumbnail", async () => {
    await page.goto("./#/review");
    await expect(page.getByTestId("review-queue-page")).toBeVisible();
    await expectDemoBanner(page);
    const rows = page.getByTestId("review-row");
    await expect(rows).toHaveCount(snapshot.documents.filter((doc) => doc.needs_review).length);
    const incompleteRow = rows.filter({ hasText: "incomplete_slip.pdf" });
    await expect(incompleteRow).toBeVisible();
    await incompleteRow.click();
    const preview = page.getByTestId("review-preview");
    await expect(preview).toContainText("incomplete_slip.pdf");
    await expect(preview).toContainText("No data extracted");
    await expect(preview).toContainText("Needs confirmation to approve");
    await expect(preview).toContainText("Validation checks on the extracted data");
    await expectImageLoaded(preview.getByTestId("review-source-preview"));
    await expect(preview).toContainText("source preview");
    await scrollToTop(page);
    await shot(page, "demo-03-review");
  });

  await test.step("findings: ignore blocking finding -> Auto-approved; persists on reload", async () => {
    await page.goto(`./#/documents/${incompleteDoc.id}?tab=findings`);
    await expect(page.getByTestId("document-detail-page")).toBeVisible();
    await expectDemoBanner(page);
    await expect(page.getByTestId("findings-panel")).toBeVisible();
    const row = page
      .getByTestId("findings-panel")
      .getByTestId("finding-row")
      .filter({ hasText: "No data extracted" });
    await expect(row).toBeVisible();
    await expect(row).toContainText("Open");

    await row.getByTestId(/^ignore-finding-/).click();
    await expect(page.getByRole("dialog")).toContainText("Ignore finding");
    await page.getByTestId("finding-note").fill("Demo: checked slip — no invoice fields");
    await page.getByTestId("finding-submit").click();
    await expectToast(page, "Finding ignored");
    await expect(row).toContainText("Ignored");
    await expect(row).toContainText("Demo: checked slip");
    // Ignoring the last blocking finding auto-approves the record (backend invariant).
    await expect(page.getByTestId("document-detail-page")).toContainText("Auto-approved");

    await page.reload();
    await expect(page.getByTestId("findings-panel")).toBeVisible();
    const persisted = page
      .getByTestId("findings-panel")
      .getByTestId("finding-row")
      .filter({ hasText: "No data extracted" });
    await expect(persisted).toContainText("Ignored");
  });

  await test.step("reset demo data via banner + confirm restores the snapshot", async () => {
    const banner = page.locator('[role="note"][aria-label="Demo mode"]');
    await banner.getByRole("button", { name: "Reset demo data" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("Reset demo data?");
    await expect(dialog).toContainText("This can't be undone.");
    await dialog.getByRole("button", { name: "Reset demo data" }).click();
    await expectToast(page, "Demo data reset");
    await expect(dialog).toBeHidden();

    // Reset refreshes live queries in place: the mounted page reflects the
    // pristine snapshot without a manual reload.
    await expect(page.getByTestId("findings-panel")).toBeVisible();
    const restored = page
      .getByTestId("findings-panel")
      .getByTestId("finding-row")
      .filter({ hasText: "No data extracted" });
    await expect(restored).toContainText("Open");
    await expect(restored.getByTestId(/^ignore-finding-/)).toBeVisible();
    await expect(page.getByTestId("document-detail-page")).toContainText("Needs review");

    await page.goto(`./#/documents/${sampleDoc.id}`);
    await expect(page.getByTestId("extraction-panel")).toBeVisible();
    await expect(page.locator('[data-testid="field-customer_name"] input')).toHaveValue(
      "Globex Corporation",
    );
  });

  await test.step("search: keyword, semantic preset (no degraded notice), unknown semantic (degraded)", async () => {
    await page.goto("./#/search");
    await expect(page.getByTestId("search-page")).toBeVisible();
    await expectDemoBanner(page);
    const input = page.getByTestId("search-input");
    const header = page.getByTestId("search-results-header");
    const cards = page.getByTestId("search-result");

    await page.getByTestId("search-mode-keyword").click();
    await expect(page.getByTestId("search-mode-keyword")).toBeChecked();
    await input.fill("INV-2026-0042");
    await page.getByTestId("search-submit").click();
    await expect(header).toBeVisible();
    await expect(header).toContainText("Keyword");
    await expect(cards.filter({ hasText: "sample_invoice.pdf" }).first()).toBeVisible();

    await page.getByTestId("search-mode-semantic").click();
    await expect(page.getByTestId("search-mode-semantic")).toBeChecked();
    await expect(header).toContainText("Semantic");
    await expect(cards.first()).toBeVisible();
    await expect(page.getByTestId("search-degraded")).toHaveCount(0);
    await scrollToTop(page);
    await shot(page, "demo-04-search");

    // "globex" has keyword hits but no precomputed semantic preset -> keyword fallback + notice.
    await input.fill("globex");
    await page.getByTestId("search-submit").click();
    await expect(page.getByTestId("search-degraded")).toBeVisible();
    await expect(page.getByTestId("search-degraded")).toContainText(
      "Some ranking signals are unavailable",
    );
    await expect(cards.first()).toBeVisible();
  });

  await test.step("reconcile: seeded report renders the diff", async () => {
    await page.goto("./#/reconcile");
    await expect(page.getByTestId("reconcile-page")).toBeVisible();
    await expectDemoBanner(page);
    await expect(page.getByTestId("reconcile-list-item")).toHaveCount(
      snapshot.reconciliations.length,
    );
    await expect(page.getByTestId("reconcile-diff")).toBeVisible();
    await expect(page.getByTestId("reconcile-status")).toContainText("Partial match");
    await expect(page.getByTestId("reconcile-field-row").first()).toBeVisible();
    expect(await page.getByTestId("reconcile-field-row").count()).toBeGreaterThanOrEqual(5);
    await scrollLocatorToTop(page, page.getByTestId("reconcile-diff"));
    await shot(page, "demo-05-reconcile");
  });

  await test.step("jobs: failed job detail, retry adds a row, screenshot", async () => {
    await page.goto("./#/jobs");
    await expect(page.getByTestId("jobs-page")).toBeVisible();
    await expectDemoBanner(page);
    const rows = page.getByTestId("jobs-row");
    await expect(rows).toHaveCount(snapshot.jobs.length);
    const failedRows = page.locator('[data-testid="jobs-row"][data-job-status="failed"]');
    await expect(failedRows).toHaveCount(1);
    await expect(failedRows).toContainText("truncated.pdf");

    await failedRows.getByTestId("jobs-row-details").click();
    await expect(page.getByTestId("job-detail")).toBeVisible();
    await expect(page.getByRole("dialog")).toContainText("UNREADABLE_PDF");
    await page.getByTestId("job-detail-close").click();
    await expect(page.getByTestId("job-detail")).toBeHidden();

    await failedRows.getByTestId("jobs-row-retry").click();
    await expectToast(page, "Job requeued");
    await expect.poll(async () => rows.count(), { timeout: 15_000 }).toBeGreaterThan(
      snapshot.jobs.length,
    );
    await scrollToTop(page);
    await shot(page, "demo-06-jobs");
  });

  await test.step("settings: system info, placeholder, hash deep-link reload", async () => {
    await page.goto("./#/settings");
    await expect(page.getByTestId("settings-page")).toBeVisible();
    await expectDemoBanner(page);
    const systemInfo = page.getByTestId("system-info");
    await expect(systemInfo).toBeVisible();
    await expect(systemInfo).toContainText("demo-snapshot");
    await expect(systemInfo).toContainText("Extraction mode");
    await expect(systemInfo).toContainText("never");
    await expect(page.getByTestId("tokens-placeholder")).toBeVisible();

    await page.reload();
    await expect(page).toHaveURL(/#\/settings$/);
    await expect(page.getByTestId("settings-page")).toBeVisible();
    await expectDemoBanner(page);
    await expect(page.getByTestId("system-info")).toContainText("demo-snapshot");
  });

  await test.step("upload: simulated processing completes and opens the demo document", async () => {
    await page.goto("./#/upload");
    await expect(page.getByTestId("upload-page")).toBeVisible();
    await expectDemoBanner(page);
    await page.getByTestId("file-input").setInputFiles(
      path.join(FIXTURES, "sample_invoice.pdf"),
    );
    await expect(page.getByText("Ready to upload (1)")).toBeVisible();
    await page.getByTestId("upload-submit").click();
    await expectToast(page, "1 document queued for processing");
    const item = page.locator('[data-testid="upload-item"]').filter({
      hasText: "sample_invoice.pdf",
    });
    await expect(item).toBeVisible();
    await expect(item).toHaveAttribute("data-status", "completed", { timeout: 15_000 });
    const viewLink = item.getByRole("link", { name: "View document" });
    await expect(viewLink).toBeVisible();
    await scrollLocatorToTop(page, page.getByTestId("upload-queue"));
    await expect(item).toBeInViewport();
    await shot(page, "demo-07-upload");
    await viewLink.click();
    await expect(page).toHaveURL(/#\/documents\/demo-doc-\d+/);
    await expect(page.getByTestId("document-detail-page")).toBeVisible();
    await expectDemoBanner(page);
    const heading = page.getByRole("heading", { name: /Sample Invoice/ });
    await expect(heading).toBeVisible();
    // Sequence counter also advances on job retries, so assert the DEMO pattern, not a fixed id.
    await expect(heading).toHaveText(/Sample Invoice · DEMO-\d{4}/);
    await expect(page.locator('[data-testid="field-invoice_number"] input')).toHaveValue(
      /^DEMO-\d{4}$/,
    );
  });

  await test.step("diagnostics: no uncaught page errors or CSP violations", async () => {
    expectCleanDiagnostics(diag);
  });
});
