import { expect, type Locator, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";

export const SHOT_DIR = process.env.PW_SHOTS_DIR ?? "/var/tmp/opencode/shots/p5";

export interface Diagnostics {
  pageErrors: string[];
  cspErrors: string[];
}

/**
 * Collect uncaught page errors and CSP violations across a whole journey.
 * Expected API responses (e.g. 409 approval blocks) are not collected here.
 */
export function attachDiagnostics(page: Page): Diagnostics {
  const diag: Diagnostics = { pageErrors: [], cspErrors: [] };
  page.on("pageerror", (error) => {
    diag.pageErrors.push(String((error as Error)?.stack ?? error));
  });
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text();
    if (/Content Security Policy|Refused to (load|execute|apply|connect|frame|run)/i.test(text)) {
      diag.cspErrors.push(text);
    }
  });
  return diag;
}

export function expectCleanDiagnostics(diag: Diagnostics): void {
  expect(diag.pageErrors, `Uncaught page errors:\n${diag.pageErrors.join("\n")}`).toEqual([]);
  expect(diag.cspErrors, `CSP violations:\n${diag.cspErrors.join("\n")}`).toEqual([]);
}

/** Close every visible toast so captures are not covered by transient feedback. */
export async function dismissToasts(page: Page): Promise<void> {
  const region = notifications(page);
  if ((await region.count()) === 0) return;
  const buttons = region.locator('button[aria-label^="Dismiss notification"]');
  for (let index = 0; index < 8; index += 1) {
    const first = buttons.first();
    if ((await first.count()) === 0) break;
    if (!(await first.isVisible().catch(() => false))) break;
    await first.click({ timeout: 1000 }).catch(() => undefined);
  }
  await expect(region.locator('[role="status"], [role="alert"]'))
    .toHaveCount(0, { timeout: 2000 })
    .catch(() => undefined);
}

export async function scrollToTop(page: Page): Promise<void> {
  await page.evaluate(() => window.scrollTo({ top: 0, left: 0 }));
  await page.waitForTimeout(60);
}

/** Scroll an element to the top of the content column, below the sticky topbar. */
export async function scrollLocatorToTop(page: Page, locator: Locator, offset = 72): Promise<void> {
  await locator.evaluate((node, gap) => {
    const rect = (node as HTMLElement).getBoundingClientRect();
    window.scrollTo({ top: Math.max(0, rect.top + window.scrollY - gap), left: 0 });
  }, offset);
  await page.waitForTimeout(160);
}

/**
 * Save a viewport screenshot into PW_SHOTS_DIR (default /var/tmp/opencode/shots/p5).
 * Avoids fullPage captures (which split sticky shells mid-page); toasts are
 * dismissed first and animations are allowed to settle.
 */
export async function shot(
  page: Page,
  name: string,
  options: { fullPage?: boolean; dismiss?: boolean; settleMs?: number } = {},
): Promise<void> {
  mkdirSync(SHOT_DIR, { recursive: true });
  if (options.dismiss !== false) await dismissToasts(page);
  await page
    .evaluate(async () => {
      if (document.fonts && typeof document.fonts.ready?.then === "function") {
        await document.fonts.ready;
      }
    })
    .catch(() => undefined);
  // Let entrance/slide/toast/paint animations settle so screenshots are deterministic.
  await page.waitForTimeout(options.settleMs ?? 450);
  await page.screenshot({
    path: path.join(SHOT_DIR, `${name}.png`),
    fullPage: options.fullPage ?? false,
  });
}

/**
 * Viewport screenshot tall enough to show the whole page (used for Dashboard /
 * Settings where KPIs, cards and status should share one clean image). Still a
 * viewport capture, so sticky elements never repeat mid-page.
 */
export async function shotExpanded(
  page: Page,
  name: string,
  options: { maxHeight?: number } = {},
): Promise<void> {
  const previous = page.viewportSize();
  try {
    if (previous) {
      const height = await page.evaluate(() =>
        Math.max(document.documentElement.scrollHeight, document.body.scrollHeight),
      );
      const target = Math.ceil(
        Math.min(Math.max(height, previous.height), options.maxHeight ?? 2400),
      );
      if (target > previous.height) {
        await page.setViewportSize({ width: previous.width, height: target });
        await page.waitForTimeout(200);
      }
    }
    await scrollToTop(page);
    await shot(page, name);
  } finally {
    if (previous) await page.setViewportSize(previous);
  }
}

/** Wait until an <img> is visible and has actually decoded pixels. */
export async function expectImageLoaded(locator: Locator): Promise<void> {
  await expect(locator).toBeVisible();
  await expect
    .poll(
      async () =>
        locator.evaluate((node: HTMLImageElement) => node.complete && node.naturalWidth > 0),
      { timeout: 15_000 },
    )
    .toBe(true);
}

/** The toast stack rendered by ToastProvider. */
export function notifications(page: Page): Locator {
  return page.getByRole("region", { name: "Notifications" });
}

/** Wait for a visible toast (success/info role=status or error role=alert) matching text. */
export async function expectToast(page: Page, text: string | RegExp): Promise<Locator> {
  const toast = notifications(page)
    .locator('[role="status"], [role="alert"]')
    .filter({ hasText: text })
    .last();
  await expect(toast).toBeVisible();
  return toast;
}

/** Select the option whose label matches the given pattern. Returns its value. */
export async function selectByText(select: Locator, pattern: RegExp): Promise<string> {
  await expect(select).toBeEnabled();
  const source = pattern.source;
  const flags = pattern.flags;
  const value = await select.evaluate(
    (node, payload) => {
      const matcher = new RegExp(payload.source, payload.flags);
      const element = node as HTMLSelectElement;
      const option = Array.from(element.options).find(
        (candidate) =>
          matcher.test((candidate.textContent ?? "").trim()) ||
          matcher.test((candidate.label ?? "").trim()),
      );
      return option ? option.value : null;
    },
    { source, flags },
  );
  if (value === null) throw new Error(`No <option> matching ${pattern} was found`);
  await select.selectOption(value);
  return value;
}

/** Numeric value from a KPI card, e.g. "5\nTotal documents..." -> 5. */
export async function kpiNumber(locator: Locator): Promise<number> {
  const text = await locator.innerText();
  const match = text.match(/[\d,]+/);
  return match ? Number(match[0].replace(/,/g, "")) : Number.NaN;
}
