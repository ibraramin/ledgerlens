import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  attachDiagnostics,
  expectCleanDiagnostics,
  expectImageLoaded,
  expectToast,
  kpiNumber,
  scrollLocatorToTop,
  scrollToTop,
  selectByText,
  shot,
  shotExpanded,
  type Diagnostics,
} from "./helpers";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES = path.resolve(HERE, "../../api/tests/fixtures");
const fixture = (relative: string): string => path.join(FIXTURES, relative);
const LIVE_URL = process.env.PW_LIVE_URL ?? "http://127.0.0.1:8088";
const DOCUMENT_URL = /\/documents\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/;
const DURATION = String.raw`(\d+ ms|\d+\.\d+ s)`;

test.describe.configure({ mode: "serial" });

const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL ?? "admin@ledgerlens.local";
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? "";

test.describe("Plan 5 live E2E (compose stack, fresh DB)", () => {
  let context: BrowserContext;
  let page: Page;
  let diag: Diagnostics;
  let sampleDocId = "";

  test.beforeAll(async ({ browser }) => {
    context = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
      baseURL: LIVE_URL,
      colorScheme: "light",
    });
    page = await context.newPage();
    diag = attachDiagnostics(page);
  });

  test.afterAll(async () => {
    await context?.close();
  });

  test("01 auth: redirect, validation, theme toggle, sign in and sign out", async () => {
    await test.step("unauthenticated / redirects to /login", async () => {
      await page.goto("/");
      await expect(page).toHaveURL(/\/login$/);
      await expect(page.getByRole("heading", { name: "Sign in", level: 1 })).toBeVisible();
    });

    await test.step("theme toggle switches light <-> dark and persists on <html>", async () => {
      const html = page.locator("html");
      await expect(html).toHaveAttribute("data-theme", "light");
      await page.getByRole("button", { name: "Switch to dark theme" }).click();
      await expect(html).toHaveAttribute("data-theme", "dark");
      await page.getByRole("button", { name: "Switch to light theme" }).click();
      await expect(html).toHaveAttribute("data-theme", "light");
    });

    await test.step("capture login page", async () => {
      await scrollToTop(page);
      await shot(page, "01-login");
    });

    await test.step("empty submit shows the validation error summary and focuses it", async () => {
      await page.getByRole("button", { name: "Sign in" }).click();
      const summary = page.locator('[role="alert"]').filter({ hasText: "Enter your work email" });
      await expect(summary).toBeVisible();
      await expect(summary).toContainText("Enter your password");
      await expect(summary).toBeFocused();
      await expect(page.getByLabel("Work email")).toHaveAttribute("aria-invalid", "true");
      await expect(page.getByLabel("Password", { exact: true })).toHaveAttribute("aria-invalid", "true");
    });

    await test.step("wrong credentials are rejected by the API", async () => {
      await page.getByLabel("Work email").fill(ADMIN_EMAIL);
      await page.getByLabel("Password", { exact: true }).fill("definitely-wrong");
      await page.getByRole("button", { name: "Sign in" }).click();
      const alert = page.locator('[role="alert"]').filter({ hasText: /Invalid email or password/i });
      await expect(alert).toBeVisible();
      await expect(page).toHaveURL(/\/login$/);
    });

    await test.step("real JWT sign in lands on the Dashboard", async () => {
      await page.getByLabel("Work email").fill(ADMIN_EMAIL);
      await page.getByLabel("Password", { exact: true }).fill(ADMIN_PASSWORD);
      await page.getByRole("button", { name: "Sign in" }).click();
      await expect(page).toHaveURL(`${LIVE_URL}/`);
      await expect(page.getByTestId("dashboard-page")).toBeVisible();
      await expect(page.getByTestId("dashboard-system-status")).toContainText("Healthy");
      // Session is a real bearer JWT stored in localStorage.
      const session = await page.evaluate(() =>
        JSON.parse(window.localStorage.getItem("ledgerlens.auth.v1") ?? "{}"),
      );
      expect(typeof session.token).toBe("string");
      expect(session.token).not.toMatch(/^stub\./);
      expect(session.token.split(".")).toHaveLength(3);
      expect(session.refreshToken).toBeTruthy();
    });

    await test.step("sign out revokes the session and returns to /login", async () => {
      await page.getByRole("button", { name: "Sign out" }).click();
      await expect(page).toHaveURL(/\/login$/);
      await expect(page.getByRole("heading", { name: "Sign in", level: 1 })).toBeVisible();
      await expect
        .poll(async () => page.evaluate(() => window.localStorage.getItem("ledgerlens.auth.v1")))
        .toBeNull();
    });

    await test.step("sign in again from the login screen", async () => {
      await page.getByLabel("Work email").fill(ADMIN_EMAIL);
      await page.getByLabel("Password", { exact: true }).fill(ADMIN_PASSWORD);
      await page.getByRole("button", { name: "Sign in" }).click();
      await expect(page).toHaveURL(`${LIVE_URL}/`);
      await expect(page.getByTestId("dashboard-page")).toBeVisible();
    });
  });

  test("02 upload sample invoice -> detail viewer, evidence overlay, correction, history, raw text", async () => {
    await test.step("upload sample_invoice.pdf and wait for Completed", async () => {
      await page.goto("/upload");
      await expect(page.getByTestId("upload-page")).toBeVisible();
      await page.getByTestId("file-input").setInputFiles(fixture("sample_invoice.pdf"));
      await expect(page.getByText("Ready to upload (1)")).toBeVisible();
      await page.getByTestId("batch-name-input").fill("P5 live e2e");
      await page.getByTestId("upload-submit").click();
      await expectToast(page, "1 document queued for processing");
      const item = page.locator('[data-testid="upload-item"]').filter({
        hasText: "sample_invoice.pdf",
      });
      await expect(item).toBeVisible();
      await expect(item).toHaveAttribute("data-status", "completed", { timeout: 45_000 });
      await expect(item.getByRole("link", { name: "View document" })).toBeVisible();
    });

    await test.step("open the document and assert extraction, PDF.js canvas and evidence bbox", async () => {
      const item = page.locator('[data-testid="upload-item"]').filter({
        hasText: "sample_invoice.pdf",
      });
      await item.getByRole("link", { name: "View document" }).click();
      await expect(page).toHaveURL(DOCUMENT_URL);
      sampleDocId = new URL(page.url()).pathname.split("/").pop() ?? "";
      expect(sampleDocId).toMatch(/^[0-9a-f-]{36}$/);
      await expect(page.getByTestId("document-detail-page")).toBeVisible();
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
      await expect(page.getByTestId("viewer-page-label")).toContainText("Page 1");
      // Clicking source-total scrolls the form into view. Park the pointer on the
      // topbar FIRST: scrolling with the cursor over a field wrapper fires its
      // onMouseEnter and would switch the active field (hiding the total box).
      await page.mouse.move(720, 24);
      await scrollToTop(page);
      await expect(page).toHaveURL(/field=total/);
      await expect(page.getByTestId("bbox-overlay")).toBeVisible();
      await expect(page.getByTestId("bbox-box").first()).toBeVisible();
      await page.waitForTimeout(500);
      await shot(page, "05-detail-extraction");
    });

    await test.step("edit customer_name, save correction, reload and verify persistence", async () => {
      const customer = page.locator('[data-testid="field-customer_name"] input');
      await expect(customer).toHaveValue("Globex Corporation");
      await customer.fill("Globex Corporation (checked)");
      await page.getByTestId("save-reason").fill("E2E check — confirmed against source");
      await page.getByTestId("save-correction").click();
      await expectToast(page, "Correction saved");
      await expect(customer).toHaveValue("Globex Corporation (checked)");

      await page.reload();
      await expect(page.getByTestId("extraction-panel")).toBeVisible();
      await expect(page.locator('[data-testid="field-customer_name"] input')).toHaveValue(
        "Globex Corporation (checked)",
      );
      await expect(page.getByTestId("document-detail-page")).toContainText("Auto-approved");
    });

    await test.step("history tab shows the correction version and audit event", async () => {
      await page.getByTestId("detail-tab-history").click();
      const history = page.getByTestId("history-panel");
      await expect(history).toBeVisible();
      await expect(history).toContainText("Version 2");
      await expect(history).toContainText("extraction.updated");
      await expect(history).toContainText("Current");
      await scrollToTop(page);
      await shot(page, "06-detail-history");
    });

    await test.step("raw text tab renders the extracted page text", async () => {
      await page.getByTestId("detail-tab-text").click();
      const rawText = page.getByTestId("raw-text-panel");
      await expect(rawText).toBeVisible();
      await expect(rawText).toContainText("INV-2026-0042");
      await expect(rawText).toContainText("Widget A");
      await scrollToTop(page);
      await shot(page, "07-detail-raw-text");
    });
  });

  test("03 upload remaining fixtures: failed job, completed queue and error code", async () => {
    await page.goto("/upload");
    await page.getByTestId("file-input").setInputFiles([
      fixture("incomplete_slip.pdf"),
      fixture("scanned_invoice.png"),
      fixture("flat_invoices.csv"),
      fixture("hostile/truncated.pdf"),
    ]);
    await expect(page.getByText("Ready to upload (4)")).toBeVisible();
    await page.getByTestId("batch-name-input").fill("P5 live e2e rest");
    await page.getByTestId("upload-submit").click();
    await expectToast(page, "4 documents queued for processing");

    const itemFor = (name: string) =>
      page.locator('[data-testid="upload-item"]').filter({ hasText: name });

    for (const name of ["incomplete_slip.pdf", "scanned_invoice.png", "flat_invoices.csv"]) {
      await expect(itemFor(name)).toHaveAttribute("data-status", "completed", {
        timeout: 45_000,
      });
    }
    const failed = itemFor("truncated.pdf");
    await expect(failed).toHaveAttribute("data-status", "failed", { timeout: 45_000 });
    await expect(failed).toContainText("UNREADABLE_PDF");
    await expect(failed).toContainText("Reprocess document");
    await expect(
      itemFor("incomplete_slip.pdf").getByRole("link", { name: "View document" }),
    ).toBeVisible();
    await scrollLocatorToTop(page, page.getByTestId("upload-queue"));
    await expect(failed).toBeInViewport();
    await shot(page, "03-upload");
  });

  test("04 review queue: 409 block, keyboard shortcuts, ignore finding, leaves queue", async () => {
    await test.step("queue lists needs-review docs and preview shows findings", async () => {
      await page.goto("/review");
      await expect(page.getByTestId("review-queue-page")).toBeVisible();
      const rows = page.getByTestId("review-row");
      await expect(rows).toHaveCount(2);
      const incompleteRow = rows.filter({ hasText: "incomplete_slip.pdf" });
      const scannedRow = rows.filter({ hasText: "scanned_invoice.png" });
      await expect(incompleteRow).toBeVisible();
      await expect(scannedRow).toBeVisible();

      await incompleteRow.click();
      const preview = page.getByTestId("review-preview");
      await expect(preview).toContainText("incomplete_slip.pdf");
      await expect(preview).toContainText("No data extracted");
      await expect(preview).toContainText("Needs confirmation to approve");
      await expect(preview).toContainText("Validation checks on the extracted data");
      await expect(preview).toContainText(
        "1 finding needs confirmation before you can approve — resolve or ignore it above.",
      );
      await expectImageLoaded(preview.getByTestId("review-source-preview"));
      await expect(preview).toContainText("source preview");
    });

    await test.step("approve is blocked with 409 feedback while a blocking finding is open", async () => {
      await page.getByTestId("review-approve").click();
      await expectToast(page, "Findings need confirmation before approval");
    });

    await test.step("screenshot queue with preview + source thumbnail", async () => {
      await scrollToTop(page);
      await shot(page, "09-review-queue");
    });

    await test.step("keyboard: ArrowDown/j/k move selection and ? opens shortcut help", async () => {
      // Queue order is created_at asc (ties may swap); assert movement generically.
      const rows = page.getByTestId("review-row");
      const firstRow = rows.first();
      const secondRow = rows.nth(1);
      await firstRow.click();
      await expect(firstRow).toHaveAttribute("aria-selected", "true");
      await expect(secondRow).toHaveAttribute("aria-selected", "false");
      await page.keyboard.press("ArrowDown");
      await expect(secondRow).toHaveAttribute("aria-selected", "true");
      await expect(firstRow).toHaveAttribute("aria-selected", "false");
      await page.keyboard.press("k");
      await expect(firstRow).toHaveAttribute("aria-selected", "true");
      await page.keyboard.press("j");
      await expect(secondRow).toHaveAttribute("aria-selected", "true");
      await page.keyboard.press("k");
      await expect(firstRow).toHaveAttribute("aria-selected", "true");
      await page.keyboard.press("?");
      await expect(page.getByTestId("review-shortcuts-help")).toBeVisible();
      await expect(page.getByRole("dialog")).toContainText("Keyboard shortcuts");
      await page.keyboard.press("Escape");
      await expect(page.getByTestId("review-shortcuts-help")).toBeHidden();
    });

    await test.step("ignore the blocking finding on the detail Findings tab", async () => {
      // Keyboard movement ends on the first row; re-select incomplete_slip explicitly.
      const incompleteRow = page
        .getByTestId("review-row")
        .filter({ hasText: "incomplete_slip.pdf" });
      await incompleteRow.click();
      await expect(page.getByTestId("review-preview")).toContainText("No data extracted");
      await page.getByTestId("review-open-detail").click();
      await expect(page).toHaveURL(DOCUMENT_URL);
      await expect(page.getByTestId("document-detail-page")).toBeVisible();
      await page.getByTestId("detail-tab-findings").click();
      const findings = page.getByTestId("findings-panel");
      await expect(findings).toBeVisible();
      const findingRow = findings
        .getByTestId("finding-row")
        .filter({ hasText: "No data extracted" });
      await expect(findingRow).toBeVisible();
      await expect(findingRow).toContainText("Open");
      await scrollToTop(page);
      await shot(page, "08-detail-findings");

      await findingRow.getByTestId(/^ignore-finding-/).click();
      const dialog = page.getByRole("dialog");
      await expect(dialog).toContainText("Ignore finding");
      await page
        .getByTestId("finding-note")
        .fill("Checked slip — no invoice fields, acceptable for this batch");
      await shot(page, "08b-finding-dialog");
      await page.getByTestId("finding-submit").click();
      await expectToast(page, "Finding ignored");

      await expect(findingRow).toContainText("Ignored");
      await expect(findingRow).toContainText("Checked slip");
      await expect(findingRow.getByTestId(/^ignore-finding-/)).toHaveCount(0);
      // Backend invariant: with no open blocking findings left, the doc auto-approves
      // and leaves the review queue (Approve invoice is no longer offered).
      await expect(page.getByTestId("document-detail-page")).toContainText("Auto-approved");
      await expect(page.getByTestId("approve-document")).toHaveCount(0);
    });

    await test.step("ignored doc is gone from /review", async () => {
      await page.goto("/review");
      await expect(page.getByTestId("review-queue-page")).toBeVisible();
      const rows = page.getByTestId("review-row");
      await expect(rows).toHaveCount(1);
      await expect(rows.filter({ hasText: "incomplete_slip.pdf" })).toHaveCount(0);
      await expect(rows.filter({ hasText: "scanned_invoice.png" })).toBeVisible();
    });
  });

  test("05 documents: list, filters, sort, row link, CSV export, deep link, mobile", async () => {
    await test.step("list shows all five documents", async () => {
      await page.goto("/documents");
      await expect(page.getByTestId("documents-page")).toBeVisible();
      const rows = page.getByTestId("documents-row");
      await expect(rows).toHaveCount(5);
      await expect(page.getByTestId("documents-summary")).toContainText("of 5 documents");
      // At 1440 the table must fit: no horizontal overflow and the row-actions
      // button fully inside the table card (the right edge must not be clipped).
      const layout = await page.evaluate(() => {
        const wrap = document.querySelector('[data-testid="documents-table"]')?.parentElement;
        const button = document.querySelector('[data-testid="documents-row-actions"]');
        if (!wrap || !button) return null;
        const wrapRect = wrap.getBoundingClientRect();
        const buttonRect = button.getBoundingClientRect();
        return {
          overflow: wrap.scrollWidth - wrap.clientWidth,
          buttonRight: buttonRect.right,
          wrapRight: wrapRect.right,
        };
      });
      expect(layout).not.toBeNull();
      expect(layout?.overflow ?? 1).toBeLessThanOrEqual(1);
      expect(layout?.buttonRight ?? 0).toBeLessThanOrEqual((layout?.wrapRight ?? 0) + 0.5);
      await scrollToTop(page);
      await shot(page, "04-documents");
    });

    await test.step("filter by status and supplier, sort toggles, clear filters", async () => {
      const rows = page.getByTestId("documents-row");
      await page.getByTestId("documents-filter-toggle").click();
      await selectByText(page.getByTestId("filter-status"), /^Failed$/);
      await expect(rows).toHaveCount(1);
      await expect(rows.first()).toContainText("truncated.pdf");
      await expect(page.getByTestId("documents-summary")).toContainText("matching filters");

      await selectByText(page.getByTestId("filter-status"), /All statuses/);
      await page.getByTestId("filter-supplier").fill("ACME");
      await expect(rows).toHaveCount(2);
      await expect(page).toHaveURL(/supplier=ACME/);

      const totalSort = page.locator('[data-testid="documents-sort"][data-sort-key="total"]');
      const totalHeader = page.locator(
        'th:has([data-testid="documents-sort"][data-sort-key="total"])',
      );
      await totalSort.click();
      await expect(page).toHaveURL(/sort=total/);
      await expect(totalHeader).toHaveAttribute("aria-sort", "descending");
      await totalSort.click();
      await expect(totalHeader).toHaveAttribute("aria-sort", "ascending");

      await page.getByTestId("documents-banner-clear").click();
      await expect(rows).toHaveCount(5);
      await expect(page).not.toHaveURL(/supplier=/);
    });

    await test.step("row link opens document detail and back returns to the list", async () => {
      const rows = page.getByTestId("documents-row");
      await rows.filter({ hasText: "sample_invoice.pdf" }).getByRole("link").first().click();
      await expect(page).toHaveURL(DOCUMENT_URL);
      await expect(page.getByTestId("document-detail-page")).toBeVisible();
      await page.goBack();
      await expect(page.getByTestId("documents-page")).toBeVisible();
      await expect(page.getByTestId("documents-row")).toHaveCount(5);
    });

    await test.step("Export CSV triggers a .csv download", async () => {
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        page.getByTestId("documents-export-csv").click(),
      ]);
      expect(download.suggestedFilename()).toMatch(/\.csv$/);
      await expectToast(page, "CSV export downloaded");
    });

    await test.step("deep link /documents?needs_review=true shows the filtered state", async () => {
      await page.goto("/documents?needs_review=true");
      const rows = page.getByTestId("documents-row");
      await expect(rows).toHaveCount(1);
      await expect(rows.first()).toContainText("scanned_invoice.png");
      await expect(page.getByTestId("documents-summary")).toContainText("matching filters");
      await expect(page.getByTestId("documents-chips-clear")).toBeVisible();
      await page.getByTestId("documents-chips-clear").click();
      await expect(rows).toHaveCount(5);
    });

    await test.step("mobile viewport (390x844) screenshot of the document cards", async () => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto("/documents");
      await expect(page.getByTestId("documents-page")).toBeVisible();
      await expect(page.getByTestId("documents-row")).toHaveCount(5);
      await scrollToTop(page);
      await shot(page, "15-mobile");
      await page.setViewportSize({ width: 1440, height: 1000 });
    });

    await test.step("unknown route renders the 404 page", async () => {
      await page.goto("/does-not-exist");
      await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
      await expect(page.getByText("The page you were looking for doesn't exist.")).toBeVisible();
      await scrollToTop(page);
      await shot(page, "16-not-found");
    });
  });

  test("06 search: keyword, hybrid, semantic, filters, empty state", async () => {
    await page.goto("/search");
    await expect(page.getByTestId("search-empty-initial")).toBeVisible();
    const input = page.getByTestId("search-input");
    const header = page.getByTestId("search-results-header");
    const cards = page.getByTestId("search-result");

    await test.step("keyword mode returns the sample invoice card with status + duration", async () => {
      await page.getByTestId("search-mode-keyword").click();
      await expect(page.getByTestId("search-mode-keyword")).toBeChecked();
      await input.fill("INV-2026-0042");
      await page.getByTestId("search-submit").click();
      await expect(header).toBeVisible();
      await expect(page.getByTestId("search-mode-keyword")).toBeChecked();
      await expect(header).toContainText("Keyword");
      await expect(page.getByTestId("search-took")).toHaveText(
        new RegExp(String.raw`^\d+ results? · ${DURATION}$`),
      );
      await expect(cards.filter({ hasText: "sample_invoice.pdf" }).first()).toBeVisible();
    });

    await test.step("hybrid and semantic modes return results with their labels", async () => {
      await page.getByTestId("search-mode-hybrid").click();
      await expect(page.getByTestId("search-mode-hybrid")).toBeChecked();
      await expect(header).toContainText("Hybrid");
      await expect(cards.first()).toBeVisible();
      await page.getByTestId("search-mode-semantic").click();
      await expect(page.getByTestId("search-mode-semantic")).toBeChecked();
      await expect(header).toContainText("Semantic");
      await expect(cards.first()).toBeVisible();
    });

    await test.step("has-findings filter narrows results; clearing restores them", async () => {
      await page.getByTestId("search-filters-toggle").click();
      await page.getByTestId("search-filter-has-findings").selectOption("yes");
      await expect(page).toHaveURL(/has_findings=true/);
      await expect(cards.filter({ hasText: "scanned_invoice.png" }).first()).toBeVisible();
      await expect(cards.filter({ hasText: "sample_invoice.pdf" })).toHaveCount(0);
      await page.getByTestId("search-clear-filters").click();
      await expect(cards.filter({ hasText: "sample_invoice.pdf" }).first()).toBeVisible();
    });

    await test.step("keyword mode results screenshot", async () => {
      await page.getByTestId("search-mode-keyword").click();
      await expect(page.getByTestId("search-mode-keyword")).toBeChecked();
      await expect(header).toContainText("Keyword");
      await expect(cards.filter({ hasText: "sample_invoice.pdf" }).first()).toBeVisible();
      await scrollToTop(page);
      await shot(page, "10-search");
    });

    await test.step("gibberish query shows the no-results state", async () => {
      // NOTE: "zzzz-no-match" tokenises to "no"/"match" and legitimately matches rows in
      // the live BM25 index; a unique gibberish token exercises the empty state.
      await input.fill("zzzzqxjv");
      await page.getByTestId("search-submit").click();
      await expect(page.getByTestId("search-empty")).toBeVisible();
      await expect(page.getByTestId("search-empty")).toContainText(
        "No documents match your search",
      );
    });
  });

  test("07 reconcile: manual pair diff and auto-match feedback", async () => {
    await page.goto("/reconcile");
    await expect(page.getByTestId("reconcile-page")).toBeVisible();
    const source = page.getByTestId("reconcile-source");
    const target = page.getByTestId("reconcile-target");
    await selectByText(source, /sample_invoice\.pdf/);
    await selectByText(target, /flat_invoices\.csv/);
    await expect(page.getByTestId("reconcile-source-record")).toHaveValue("0");
    await expect(page.getByTestId("reconcile-target-record")).toHaveValue("0");

    await page.getByTestId("reconcile-run").click();
    await expect(page.getByTestId("reconcile-diff")).toBeVisible();
    await expect(page.getByTestId("reconcile-status")).toContainText("Partial match");
    await expect(page.getByTestId("reconcile-field-row").first()).toBeVisible();
    expect(await page.getByTestId("reconcile-field-row").count()).toBeGreaterThanOrEqual(5);
    await expect(page.getByTestId("reconcile-line-items")).toBeVisible();
    await scrollLocatorToTop(page, page.getByTestId("reconcile-diff"));
    await shot(page, "11-reconcile");

    await page.getByTestId("reconcile-auto").click();
    await expectToast(page, /No new matches found|reconciliation\(s\) created/);
  });

  test("08 jobs: failed job detail, retry, bulk reprocess feedback", async () => {
    await page.goto("/jobs");
    await expect(page.getByTestId("jobs-page")).toBeVisible();
    await expect(page.getByTestId("jobs-table")).toBeVisible();
    const rows = page.getByTestId("jobs-row");
    await expect.poll(async () => rows.count()).toBeGreaterThanOrEqual(5);

    const failedRow = page
      .locator('[data-testid="jobs-row"][data-job-status="failed"]')
      .filter({ hasText: "truncated.pdf" });
    await expect(failedRow).toBeVisible();
    await failedRow.getByTestId("jobs-row-details").click();
    const detail = page.getByTestId("job-detail");
    await expect(detail).toBeVisible();
    await expect(page.getByRole("dialog")).toContainText("UNREADABLE_PDF");
    await shot(page, "12-jobs");

    const beforeCount = await rows.count();
    await page.getByTestId("job-retry").click();
    await expectToast(page, "Job requeued");
    await expect(detail).toBeHidden();
    await expect.poll(async () => rows.count(), { timeout: 15_000 }).toBeGreaterThan(beforeCount);

    await page.getByTestId("jobs-reprocess-all").click();
    await expectToast(page, /No failed jobs to reprocess|failed job\(s\) requeued/);
  });

  test("09 settings + dashboard: system info, dark theme persistence, KPIs", async () => {
    await test.step("settings renders system info, token placeholder and appearance", async () => {
      await page.goto("/settings");
      await expect(page.getByTestId("settings-page")).toBeVisible();
      const systemInfo = page.getByTestId("system-info");
      await expect(systemInfo).toBeVisible();
      await expect(systemInfo).toContainText("Extraction mode");
      await expect(systemInfo).toContainText("never");
      await expect(systemInfo).toContainText("hash");
      await expect(systemInfo).toContainText("lexical");
      await expect(systemInfo).toContainText("Service healthy");
      await expect(systemInfo).toContainText("Ready");
      await expect(systemInfo).not.toContainText(/unavailable|not ready/i);
      await expect(page.getByTestId("tokens-card")).toBeVisible();
      await expect(page.getByTestId("appearance-section")).toBeVisible();

      await test.step("create an API token (shown once), then revoke it", async () => {
        await page.getByLabel("Token name").fill("E2E smoke token");
        await page.getByTestId("token-create").click();
        const created = page.getByTestId("token-created");
        await expect(created).toBeVisible();
        const plaintext = (await page.getByTestId("token-created-value").innerText()).trim();
        expect(plaintext.startsWith("ll_")).toBe(true);
        await page.getByTestId("token-created-dismiss").click();
        await expect(page.getByTestId("token-created")).toHaveCount(0);
        const row = page.getByTestId("token-row").filter({ hasText: "E2E smoke token" });
        await expect(row).toBeVisible();
        await expect(row).toContainText("Active");
        await expect(row).toContainText(plaintext.slice(0, 11));
      });

      await page.getByTestId("settings-theme-dark").click();
      await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
      await shotExpanded(page, "13-settings-dark");

      await test.step("revoke the token from the list", async () => {
        const row = page.getByTestId("token-row").filter({ hasText: "E2E smoke token" });
        await row.getByTestId("token-revoke").click();
        await expect(row).toContainText("Revoked", { timeout: 10_000 });
        await expect(row.getByTestId("token-revoke")).toHaveCount(0);
      });

      await page.reload();
      await expect(page.getByTestId("settings-page")).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    });

    await test.step("dashboard shows non-zero KPIs, charts, recent docs and Healthy status", async () => {
      await page.goto("/");
      await expect(page.getByTestId("dashboard-page")).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
      const total = page.getByTestId("kpi-total-documents");
      await expect(total).toBeVisible();
      await expect(total).toContainText("5");
      expect(await kpiNumber(total)).toBeGreaterThan(0);
      const needsReview = page.getByTestId("kpi-needs-review");
      expect(await kpiNumber(needsReview)).toBeGreaterThan(0);
      await expect(needsReview).toContainText("2 documents waiting for review");
      await expect(needsReview).toContainText("1 document failed or unprocessed");
      expect(await kpiNumber(page.getByTestId("kpi-open-findings"))).toBeGreaterThan(0);
      expect(await kpiNumber(page.getByTestId("kpi-queue-depth"))).toBeGreaterThanOrEqual(0);

      const systemStatus = page.getByTestId("dashboard-system-status");
      await expect(systemStatus).toContainText("Healthy");
      await expect(systemStatus).toContainText("Ready");
      await expect(systemStatus).not.toContainText(/unavailable|not ready/i);
      await expect(page.getByTestId("dashboard-recent-documents")).toBeVisible();
      await expect(page.getByTestId("dashboard-volume-chart")).toBeVisible();
      await expect(page.getByTestId("dashboard-findings-chart")).toBeVisible();
      await expect(page.getByTestId("dashboard-empty-state")).toHaveCount(0);
      await shotExpanded(page, "14-dashboard-dark");
    });

    await test.step("switch to light from the topbar and capture the light dashboard", async () => {
      await page.getByRole("button", { name: "Switch to light theme" }).click();
      await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
      const systemStatus = page.getByTestId("dashboard-system-status");
      await expect(systemStatus).toContainText("Healthy");
      await expect(systemStatus).toContainText("Ready");
      await expect(systemStatus).not.toContainText(/unavailable|not ready/i);
      await shotExpanded(page, "02-dashboard");
    });
  });

  test("10 diagnostics: no uncaught page errors or CSP violations", async () => {
    expectCleanDiagnostics(diag);
  });
});
