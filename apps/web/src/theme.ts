/**
 * Theme handling for LedgerLens (light / dark, class-based on <html>).
 *
 * - `initTheme()` is called once from main.tsx before the first render. It
 *   reads the stored preference (`ledgerlens.theme` = "dark" | "light") and
 *   falls back to `prefers-color-scheme` on first load. No inline script in
 *   index.html (strict CSP), so the boot happens here.
 * - `useTheme()` returns the current theme plus a `toggleTheme()` that applies
 *   the class, persists the choice and keeps every mounted consumer in sync.
 */
import { useCallback, useEffect, useState } from "react";

export type Theme = "dark" | "light";

export const THEME_STORAGE_KEY = "ledgerlens.theme";

const listeners = new Set<(theme: Theme) => void>();

function isTheme(value: unknown): value is Theme {
  return value === "dark" || value === "light";
}

function readStoredTheme(): Theme | null {
  try {
    const value = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isTheme(value) ? value : null;
  } catch {
    return null;
  }
}

function prefersDark(): boolean {
  try {
    return typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
  } catch {
    return false;
  }
}

/** Stored choice first; otherwise the operating system preference. */
export function getInitialTheme(): Theme {
  if (typeof window === "undefined") return "light";
  return readStoredTheme() ?? (prefersDark() ? "dark" : "light");
}

/** Apply the theme to <html>: class for Tailwind's `dark:` variant + color-scheme. */
export function applyTheme(theme: Theme): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.classList.toggle("dark", theme === "dark");
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
}

function notify(theme: Theme): void {
  for (const listener of listeners) listener(theme);
}

/** Current theme, preferring what is already on the DOM (keeps init + hooks aligned). */
function currentTheme(): Theme {
  if (typeof document !== "undefined") {
    const root = document.documentElement;
    if (root.dataset.theme === "dark" || root.dataset.theme === "light") {
      return root.dataset.theme;
    }
    if (root.classList.contains("dark")) return "dark";
    // initTheme() has not run yet (e.g. isolated test render): initialise lazily.
  }
  const initial = getInitialTheme();
  applyTheme(initial);
  return initial;
}

function persistTheme(theme: Theme): void {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    /* Storage can be unavailable (private mode / quota); the DOM still updates. */
  }
}

/**
 * Boot-time theme initialisation. Call once in main.tsx before rendering.
 * The preference is read once; later OS theme changes are not followed.
 */
export function initTheme(): void {
  if (typeof document === "undefined") return;
  applyTheme(getInitialTheme());
}

export interface UseThemeResult {
  theme: Theme;
  toggleTheme: () => void;
  setTheme: (theme: Theme) => void;
}

export function useTheme(): UseThemeResult {
  const [theme, setThemeState] = useState<Theme>(() => currentTheme());

  // Keep this hook instance in sync with toggles made by other components
  // and with changes made in another browser tab.
  useEffect(() => {
    const onLocalChange = (next: Theme) => setThemeState(next);
    listeners.add(onLocalChange);
    const onStorage = (event: StorageEvent) => {
      if (event.key !== THEME_STORAGE_KEY || !isTheme(event.newValue)) return;
      applyTheme(event.newValue);
      setThemeState(event.newValue);
    };
    window.addEventListener("storage", onStorage);
    // If another component initialised or changed the theme before this effect ran.
    const domTheme = document.documentElement.dataset.theme;
    if (isTheme(domTheme)) setThemeState(domTheme);
    return () => {
      listeners.delete(onLocalChange);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const setTheme = useCallback((next: Theme) => {
    applyTheme(next);
    persistTheme(next);
    setThemeState(next);
    notify(next);
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme(currentTheme() === "dark" ? "light" : "dark");
  }, [setTheme]);

  return { theme, toggleTheme, setTheme };
}
