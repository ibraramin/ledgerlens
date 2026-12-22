import type { LedgerApi } from "../data/DataContext";

/**
 * Placeholder demo API factory. The demo snapshot agent replaces this module
 * with the in-browser store (MiniSearch index, in-memory edits, reset).
 */
export function createDemoApi(): LedgerApi {
  throw new Error("Demo snapshot not built yet");
}
