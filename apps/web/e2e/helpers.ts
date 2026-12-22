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

/** Save a screenshot into PW_SHOTS_DIR (default /var/tmp/opencode/shots/p5). */
export async function shot(
  page: Page,
  name: string,
  options: { fullPage?: boolean } = {},
): Promise<void> {
  mkdirSync(SHOT_DIR, { recursive: true });
  await page
    .evaluate(async () => {
      if (document.fonts && typeof document.fonts.ready?.then === "function") {
        await document.fonts.ready;
      }
    })
    .catch(() => undefined);
  // Let entrance/slide/toast animations settle so screenshots are deterministic
  // and never catch a dialog or toast mid-transition.
  await page.waitForTimeout(300);
  await page.screenshot({
    path: path.join(SHOT_DIR, `${name}.png`),
    fullPage: options.fullPage ?? true,
  });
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
