/** Base URL helpers shared by the API client and auth/session code. */
export const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

/** Absolute (or base-prefixed) URL for a backend path. */
export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  return `${API_BASE}${path}`;
}
