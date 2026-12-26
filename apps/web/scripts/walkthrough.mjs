// Plan 8 walkthrough recorder: drives the real LedgerLens compose stack and records
// a 1440x900 browser video with a caption lower-third and a visible cursor marker.
// Run through scripts/walkthrough.sh (handles stack + narration + ffmpeg assembly).
//
// Required env:
//   WALK_EMAIL, WALK_PASSWORD   admin login for the local stack
//   WALK_NARRATION              narration.json from scripts/walkthrough_video.py prepare
// Optional env:
//   WALK_BASE_URL (http://127.0.0.1:8088), WALK_OUT_DIR (/var/tmp/opencode/p8-walkthrough)
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES = path.resolve(HERE, "../../api/tests/fixtures");
const BASE = process.env.WALK_BASE_URL ?? "http://127.0.0.1:8088";
const EMAIL = process.env.WALK_EMAIL ?? "";
const PASSWORD = process.env.WALK_PASSWORD ?? "";
const OUT = process.env.WALK_OUT_DIR ?? "/var/tmp/opencode/p8-walkthrough";
const NARRATION_PATH = process.env.WALK_NARRATION ?? path.join(OUT, "narration/narration.json");
if (!EMAIL || !PASSWORD) throw new Error("WALK_EMAIL and WALK_PASSWORD are required");

const narration = JSON.parse(fs.readFileSync(NARRATION_PATH, "utf8"));
const narrationSeconds = Object.fromEntries(
  narration.chapters.map((chapter) => [chapter.id, Number(chapter.seconds)]),
);

const VIDEO_DIR = path.join(OUT, "video");
fs.rmSync(VIDEO_DIR, { recursive: true, force: true });
fs.mkdirSync(VIDEO_DIR, { recursive: true });

const fixture = (relative) => path.join(FIXTURES, relative);
const log = (message) => console.log(`[walk] ${message}`);

async function waitUntil(check, label, timeoutMs = 180_000, intervalMs = 300) {
  const deadline = Date.now() + timeoutMs;
  let lastError = null;
  while (Date.now() < deadline) {
    try {
      if (await check()) return;
    } catch (error) {
      lastError = error;
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
  throw new Error(`timed out waiting for ${label}${lastError ? `: ${lastError}` : ""}`);
}

// Initialization script: caption lower-third + visible cursor dot survive navigations.
function installOverlay() {
  const install = () => {
    const caption = (() => {
      try {
        return localStorage.getItem("ll_walk_caption") ?? "";
      } catch {
        return "";
      }
    })();
    let box = document.getElementById("__walk_caption");
    if (!box) {
      box = document.createElement("div");
      box.id = "__walk_caption";
      box.style.cssText =
        "position:fixed;left:24px;bottom:24px;z-index:2147483640;display:flex;align-items:center;gap:12px;" +
        "padding:12px 20px 12px 14px;border-radius:14px;background:rgba(9,12,17,0.88);color:#f8fafc;" +
        "font:600 19px/1.3 ui-sans-serif,system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;" +
        "box-shadow:0 12px 36px rgba(0,0,0,0.38);pointer-events:none;max-width:1120px;";
      const badge = document.createElement("span");
      badge.textContent = "LedgerLens";
      badge.style.cssText =
        "background:#16a34a;color:#ffffff;border-radius:8px;padding:5px 10px;font-size:13px;" +
        "font-weight:700;letter-spacing:0.3px;text-transform:uppercase;";
      const text = document.createElement("span");
      text.id = "__walk_caption_text";
      text.textContent = caption;
      box.appendChild(badge);
      box.appendChild(text);
      document.body.appendChild(box);
    } else {
      const text = document.getElementById("__walk_caption_text");
      if (text) text.textContent = caption;
    }
    if (!document.getElementById("__walk_cursor")) {
      const dot = document.createElement("div");
      dot.id = "__walk_cursor";
      dot.style.cssText =
        "position:fixed;left:720px;top:450px;width:20px;height:20px;border-radius:50%;" +
        "border:2.5px solid #ffffff;background:rgba(22,163,74,0.55);" +
        "box-shadow:0 0 0 2px rgba(0,0,0,0.55),0 4px 10px rgba(0,0,0,0.35);" +
        "transform:translate(-50%,-50%);z-index:2147483647;pointer-events:none;";
      document.body.appendChild(dot);
      document.addEventListener(
        "mousemove",
        (event) => {
          dot.style.left = `${event.clientX}px`;
          dot.style.top = `${event.clientY}px`;
        },
        true,
      );
    }
  };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", install);
  } else {
    install();
  }
}

const browser = await chromium.launch({ headless: process.env.WALK_HEADED !== "1" });
const videoStart = Date.now();
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  recordVideo: { dir: VIDEO_DIR, size: { width: 1440, height: 900 } },
  acceptDownloads: true,
  locale: "en-US",
  colorScheme: "light",
});
await context.addInitScript(installOverlay);
const page = await context.newPage();
page.setDefaultTimeout(30_000);
const chapters = [];
let current = null;
const clientErrors = [];
page.on("pageerror", (error) => clientErrors.push(String(error)));

const now = () => (Date.now() - videoStart) / 1000;

async function setCaption(text) {
  await page.evaluate((value) => {
    try {
      localStorage.setItem("ll_walk_caption", value);
    } catch {
      // ignore storage unavailability
    }
    const el = document.getElementById("__walk_caption_text");
    if (el) el.textContent = value;
  }, text);
}

async function startChapter(id, label) {
  current = { id, label, start: now() };
  await setCaption(label);
  log(`START ${id} @ ${current.start.toFixed(1)}s — ${label}`);
}

async function finishChapter() {
  const need = (narrationSeconds[current.id] ?? 14) + 1.2;
  const elapsed = now() - current.start;
  if (elapsed < need) await page.waitForTimeout((need - elapsed) * 1000);
  current.end = now();
  const finished = current;
  chapters.push(finished);
  current = null;
  log(`END   ${finished.id} @ ${finished.end.toFixed(1)}s (dur ${(finished.end - finished.start).toFixed(1)}s, narration ${narrationSeconds[finished.id]?.toFixed(1)}s)`);
}

async function point(locator) {
  const box = await locator.boundingBox();
  if (!box) throw new Error("element has no bounding box");
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 10 });
  await page.waitForTimeout(200);
}

async function click(locator) {
  await locator.waitFor({ state: "visible" });
  await locator.scrollIntoViewIfNeeded();
  await point(locator);
  await locator.click();
}

async function fill(locator, value) {
  await locator.waitFor({ state: "visible" });
  await locator.click();
  await locator.fill(value);
}

async function selectByText(select, pattern) {
  await select.waitFor({ state: "visible" });
  const value = await select.evaluate((node, payload) => {
    const matcher = new RegExp(payload.source, payload.flags);
    const options = Array.from(node.options);
    const option = options.find(
      (candidate) => matcher.test((candidate.textContent ?? "").trim()) || matcher.test((candidate.label ?? "").trim()),
    );
    return option ? option.value : null;
  }, { source: pattern.source, flags: pattern.flags });
  if (value === null) throw new Error(`no option matching ${pattern}`);
  await select.selectOption(value);
}

async function toast(pattern) {
  const region = page.getByRole("region", { name: "Notifications" });
  const item = region.locator('[role="status"], [role="alert"]').filter({ hasText: pattern }).last();
  await item.waitFor({ state: "visible", timeout: 20_000 });
  await page.waitForTimeout(500);
}

try {
  // ---------------------------------------------------------------- 1. sign in
  await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
  await page.waitForURL(/\/login$/);
  await page.getByRole("heading", { name: "Sign in", level: 1 }).waitFor({ state: "visible" });
  await startChapter("intro", "01 · Sign in to LedgerLens");
  await page.waitForTimeout(700);
  await fill(page.getByLabel("Work email"), EMAIL);
  await page.waitForTimeout(250);
  await fill(page.getByLabel("Password", { exact: true }), PASSWORD);
  await page.waitForTimeout(250);
  await click(page.getByRole("button", { name: "Sign in" }));
  await page.waitForURL(`${BASE}/`);
  await page.getByTestId("dashboard-page").waitFor({ state: "visible" });
  await page.getByTestId("dashboard-system-status").waitFor({ state: "visible" });
  await finishChapter();

  // --------------------------------------------------------------- 2. upload
  await page.goto(`${BASE}/upload`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("upload-page").waitFor({ state: "visible" });
  await startChapter("upload", "02 · Upload a mixed batch");
  await page.getByTestId("file-input").setInputFiles([
    fixture("sample_invoice.pdf"),
    fixture("incomplete_slip.pdf"),
    fixture("scanned_invoice.png"),
    fixture("flat_invoices.csv"),
    fixture("hostile/truncated.pdf"),
  ]);
  await page.getByText("Ready to upload (5)").waitFor({ state: "visible" });
  await page.waitForTimeout(600);
  await fill(page.getByTestId("batch-name-input"), "Walkthrough batch");
  await page.waitForTimeout(500);
  await click(page.getByTestId("upload-submit"));
  await toast(/queued for processing/);
  const itemFor = (name) => page.locator('[data-testid="upload-item"]').filter({ hasText: name });
  for (const name of ["sample_invoice.pdf", "incomplete_slip.pdf", "scanned_invoice.png", "flat_invoices.csv"]) {
    await waitUntil(async () => (await itemFor(name).getAttribute("data-status")) === "completed", `${name} completed`, 240_000, 500);
    log(`${name} completed`);
  }
  await waitUntil(async () => (await itemFor("truncated.pdf").getAttribute("data-status")) === "failed", "truncated.pdf failed", 60_000, 500);
  await page.waitForTimeout(800);
  const uploadQueue = page.getByTestId("upload-queue");
  if (await uploadQueue.count()) {
    await uploadQueue.scrollIntoViewIfNeeded().catch(() => undefined);
  }
  await page.waitForTimeout(1200);
  await finishChapter();

  // ------------------------------------------------------------- 3. detail
  await click(itemFor("sample_invoice.pdf").getByRole("link", { name: "View document" }));
  await page.waitForURL(/\/documents\/[0-9a-f-]{36}/);
  await page.getByTestId("document-detail-page").waitFor({ state: "visible" });
  await startChapter("detail", "03 · Extraction and evidence overlay");
  await page.getByTestId("extraction-panel").waitFor({ state: "visible" });
  await waitUntil(async () => (await page.getByText("INV-2026-0042").count()) > 0, "invoice number visible", 20_000, 250);
  await waitUntil(
    async () =>
      page.evaluate(() => {
        const canvas = document.querySelector('[data-testid="document-viewer"] canvas');
        return Boolean(canvas && canvas.width > 0 && canvas.height > 0);
      }),
    "PDF canvas rendered",
    45_000,
    300,
  );
  await page.waitForTimeout(900);
  await click(page.getByTestId("source-total"));
  await page.waitForURL(/field=total/);
  await page.getByTestId("bbox-overlay").waitFor({ state: "visible" });
  await page.getByTestId("bbox-box").first().waitFor({ state: "visible" });
  await page.mouse.move(720, 24, { steps: 8 });
  await page.evaluate(() => window.scrollTo({ top: 0, left: 0 }));
  await page.waitForTimeout(1600);
  await finishChapter();

  // ---------------------------------------------------------- 4. correction
  await startChapter("correct", "04 · Correction, revalidation and audit history");
  const customer = page.locator('[data-testid="field-customer_name"] input');
  await customer.waitFor({ state: "visible" });
  await page.waitForTimeout(500);
  await fill(customer, "Globex Corporation (walkthrough check)");
  await page.waitForTimeout(300);
  await fill(page.getByTestId("save-reason"), "Walkthrough — verified against source");
  await page.waitForTimeout(400);
  await click(page.getByTestId("save-correction"));
  await toast("Correction saved");
  await page.waitForTimeout(700);
  await click(page.getByTestId("detail-tab-history"));
  await page.getByTestId("history-panel").waitFor({ state: "visible" });
  await waitUntil(
    async () => ((await page.getByTestId("history-panel").innerText()) ?? "").includes("Version 2"),
    "Version 2 in history",
    20_000,
    300,
  );
  await page.waitForTimeout(1000);
  await finishChapter();

  // -------------------------------------------------------- 5. review queue
  await page.goto(`${BASE}/review`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("review-queue-page").waitFor({ state: "visible" });
  await startChapter("review", "05 · Review queue and blocking findings");
  const reviewRow = page.getByTestId("review-row").filter({ hasText: "incomplete_slip.pdf" }).first();
  await reviewRow.waitFor({ state: "visible" });
  await click(reviewRow);
  const preview = page.getByTestId("review-preview");
  await preview.waitFor({ state: "visible" });
  await waitUntil(async () => (await preview.innerText()).includes("No data extracted"), "review preview findings", 20_000, 250);
  await page.waitForTimeout(900);
  await click(page.getByTestId("review-approve"));
  await toast(/Findings need confirmation before approval/);
  await page.waitForTimeout(500);
  // Shortcut "?" is handled by the queue list container (onKeyDown); re-focus the selected row
  // after clicking Approve in the preview pane.
  await click(reviewRow);
  await page.getByTestId("review-preview").waitFor({ state: "visible" });
  await page.waitForTimeout(350);
  await page.keyboard.press("?");
  await page.getByTestId("review-shortcuts-help").waitFor({ state: "visible" });
  await page.waitForTimeout(1400);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(500);
  await finishChapter();

  // -------------------------------------------------------------- 6. search
  await page.goto(`${BASE}/search`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("search-empty-initial").waitFor({ state: "visible" });
  await startChapter("search", "06 · Keyword, semantic and hybrid search");
  const searchInput = page.getByTestId("search-input");
  const header = page.getByTestId("search-results-header");
  const cards = page.getByTestId("search-result");
  await click(page.getByTestId("search-mode-keyword"));
  await fill(searchInput, "INV-2026-0042");
  await click(page.getByTestId("search-submit"));
  await header.waitFor({ state: "visible" });
  await waitUntil(async () => ((await header.textContent()) ?? "").includes("Keyword"), "keyword header", 15_000, 200);
  await cards.filter({ hasText: "sample_invoice.pdf" }).first().waitFor({ state: "visible" });
  await page.waitForTimeout(1200);
  await click(page.getByTestId("search-mode-hybrid"));
  await waitUntil(async () => ((await header.textContent()) ?? "").includes("Hybrid"), "hybrid header", 15_000, 200);
  await cards.first().waitFor({ state: "visible" });
  await page.waitForTimeout(1200);
  await click(page.getByTestId("search-mode-semantic"));
  await waitUntil(async () => ((await header.textContent()) ?? "").includes("Semantic"), "semantic header", 15_000, 200);
  await cards.first().waitFor({ state: "visible" });
  await page.waitForTimeout(1000);
  await click(page.getByTestId("search-mode-hybrid"));
  await waitUntil(async () => ((await header.textContent()) ?? "").includes("Hybrid"), "hybrid header again", 15_000, 200);
  await cards.first().waitFor({ state: "visible" });
  await click(page.getByTestId("search-filters-toggle"));
  await page.waitForTimeout(500);
  const findingsFilter = page.getByTestId("search-filter-has-findings");
  await findingsFilter.waitFor({ state: "visible" });
  await point(findingsFilter);
  await findingsFilter.selectOption("yes");
  await waitUntil(async () => page.url().includes("has_findings=true"), "has_findings filter applied", 15_000, 200);
  await page.waitForTimeout(1000);
  await page.evaluate(() => window.scrollTo({ top: 0, left: 0 }));
  await finishChapter();

  // ----------------------------------------------------------- 7. reconcile
  await page.goto(`${BASE}/reconcile`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("reconcile-page").waitFor({ state: "visible" });
  await startChapter("reconcile", "07 · Reconcile a PDF invoice against a CSV ledger");
  const source = page.getByTestId("reconcile-source");
  const target = page.getByTestId("reconcile-target");
  await point(source);
  await selectByText(source, /sample_invoice\.pdf/);
  await page.waitForTimeout(400);
  await point(target);
  await selectByText(target, /flat_invoices\.csv/);
  await page.waitForTimeout(600);
  await click(page.getByTestId("reconcile-run"));
  await page.getByTestId("reconcile-diff").waitFor({ state: "visible" });
  const status = page.getByTestId("reconcile-status");
  await waitUntil(async () => (await status.innerText()).includes("Partial match"), "partial match status", 15_000, 250);
  await waitUntil(async () => (await page.getByTestId("reconcile-field-row").count()) >= 5, "reconcile field rows", 15_000, 250);
  await page.getByTestId("reconcile-diff").scrollIntoViewIfNeeded();
  await page.waitForTimeout(1800);
  await finishChapter();

  // ---------------------------------------------------------------- 8. jobs
  await page.goto(`${BASE}/jobs`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("jobs-page").waitFor({ state: "visible" });
  await page.getByTestId("jobs-table").waitFor({ state: "visible" });
  await startChapter("jobs", "08 · Background jobs and structured failures");
  await waitUntil(async () => (await page.getByTestId("jobs-row").count()) >= 5, "job rows", 20_000, 300);
  const failedRow = page
    .locator('[data-testid="jobs-row"][data-job-status="failed"]')
    .filter({ hasText: "truncated.pdf" })
    .first();
  await failedRow.waitFor({ state: "visible" });
  await click(failedRow.getByTestId("jobs-row-details"));
  const dialog = page.getByRole("dialog");
  await dialog.waitFor({ state: "visible" });
  await waitUntil(async () => ((await dialog.innerText()) ?? "").includes("UNREADABLE_PDF"), "failed job error code", 15_000, 250);
  await page.waitForTimeout(2200);
  await page.keyboard.press("Escape").catch(() => undefined);
  await page.waitForTimeout(500);
  await finishChapter();

  // -------------------------------------------------------------- 9. wrap-up
  await page.goto(`${BASE}/settings`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("settings-page").waitFor({ state: "visible" });
  await startChapter("wrapup", "09 · Dashboard, settings and measured results");
  await page.getByTestId("system-info").waitFor({ state: "visible" });
  await page.waitForTimeout(1200);
  await page.getByTestId("tokens-card").scrollIntoViewIfNeeded().catch(() => undefined);
  await page.waitForTimeout(1600);
  await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("dashboard-page").waitFor({ state: "visible" });
  const systemStatus = page.getByTestId("dashboard-system-status");
  await waitUntil(async () => ((await systemStatus.innerText()) ?? "").includes("Healthy"), "dashboard healthy", 15_000, 300);
  await page.waitForTimeout(1800);

  // Closing title card with measured P7 results (source: docs/EVALUATION.md, docs/BENCHMARKS.md).
  await page.evaluate(() => {
    const card = document.createElement("div");
    card.id = "__walk_endcard";
    card.style.cssText =
      "position:fixed;inset:0;z-index:2147483645;background:rgba(6,9,14,0.95);color:#f8fafc;" +
      "display:flex;align-items:center;justify-content:center;font:400 22px/1.55 ui-sans-serif,system-ui," +
      "-apple-system,'Segoe UI',Roboto,sans-serif;";
    const inner = document.createElement("div");
    inner.style.cssText = "max-width:1160px;padding:56px 64px;";
    const stats = [
      "Synthetic extraction: 0.999 exact / 99.4% table exact (deterministic) · 0.998 / 96.7% (hybrid)",
      "Validation: 64/64 detected, clean FPR 1/72 · hallucination 0/52 · prompt injection 0/5",
      "1,000-page digital ingest: 3.12 s median · OCR warm 2.14 pages/s · 200-doc batch 15.62 s",
      "Search (36 queries): keyword MRR 0.935 · hybrid 0.884 · hybrid + rerank 0.917",
      "Docker Compose local stack · CI + Playwright E2E · evaluation report committed",
    ];
    const title = document.createElement("div");
    title.textContent = "LedgerLens — measured results";
    title.style.cssText = "font-size:46px;font-weight:750;letter-spacing:-0.5px;margin-bottom:10px;";
    const sub = document.createElement("div");
    sub.textContent = "Offline AI document intelligence · FastAPI · Celery · PostgreSQL/ParadeDB + pgvector · React";
    sub.style.cssText = "color:#94a3b8;font-size:21px;margin-bottom:30px;";
    inner.appendChild(title);
    inner.appendChild(sub);
    const list = document.createElement("ul");
    list.style.cssText = "margin:0 0 32px 0;padding-left:26px;display:grid;gap:12px;";
    for (const stat of stats) {
      const li = document.createElement("li");
      li.textContent = stat;
      list.appendChild(li);
    }
    inner.appendChild(list);
    const links = document.createElement("div");
    links.innerHTML =
      '<div style="font-size:23px;color:#86efac;font-weight:600;">github.com/ibraramin/ledgerlens</div>' +
      '<div style="font-size:23px;color:#86efac;font-weight:600;margin-top:6px;">ibraramin.github.io/ledgerlens</div>' +
      '<div style="font-size:18px;color:#94a3b8;margin-top:16px;">docs: EVALUATION.md · BENCHMARKS.md · ARCHITECTURE.md · SCHEMA.md · PROMPTS.md · AI_DISCLOSURE.md</div>';
    inner.appendChild(links);
    card.appendChild(inner);
    document.body.appendChild(card);
  });
  await page.waitForTimeout(2000);
  await finishChapter();
  await page.waitForTimeout(700);

  if (clientErrors.length) {
    log(`WARNING: ${clientErrors.length} page error(s): ${clientErrors.slice(0, 3).join(" | ")}`);
  }
} finally {
  const video = page.video();
  await context.close();
  let videoPath = null;
  try {
    videoPath = await video.path();
  } catch {
    // video path is best-effort; assembler falls back to newest webm
  }
  await browser.close();
  if (chapters.length) {
    const payload = { base: BASE, recordedAt: new Date().toISOString(), videoStart, videoPath, chapters };
    fs.writeFileSync(path.join(OUT, "timings.json"), JSON.stringify(payload, null, 2) + "\n", "utf8");
    log(`timings -> ${path.join(OUT, "timings.json")} (${chapters.length} chapters)${videoPath ? `, video ${videoPath}` : ""}`);
  }
}
