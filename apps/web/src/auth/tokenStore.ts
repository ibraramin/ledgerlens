/**
 * Auth token storage for real JWT sessions (Plan 6).
 *
 * Stored in localStorage under `ledgerlens.auth.v1`: short-lived access token,
 * rotating refresh token, user identity and expiry. Demo mode keeps using a
 * local stub session (`stub.<random>`) that never leaves the browser.
 */

export const AUTH_STORAGE_KEY = "ledgerlens.auth.v1";
export const AUTH_STORAGE_EVENT = "ledgerlens:auth";
export const AUTH_TTL_MS = 12 * 60 * 60 * 1000;

export interface StoredAuth {
  token: string;
  email: string;
  name: string;
  expiresAt: number;
  refreshToken?: string;
  role?: string;
  userId?: string;
}

export interface AuthInput {
  token: string;
  email: string;
  name: string;
  expiresAt?: number;
  refreshToken?: string;
  role?: string;
  userId?: string;
}

function storage(): Storage | null {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      return window.localStorage;
    }
    if (typeof localStorage !== "undefined") return localStorage;
  } catch {
    // Storage can be blocked (private mode / sandboxed iframe).
  }
  return null;
}

function isStoredAuth(value: unknown): value is StoredAuth {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.token === "string" &&
    candidate.token.length > 0 &&
    typeof candidate.email === "string" &&
    typeof candidate.name === "string" &&
    typeof candidate.expiresAt === "number" &&
    Number.isFinite(candidate.expiresAt)
  );
}

function notifyAuthChange(): void {
  if (typeof window === "undefined") return;
  try {
    window.dispatchEvent(new Event(AUTH_STORAGE_EVENT));
  } catch {
    // ignore
  }
}

/** Read raw stored auth (even if expired). Returns null when missing/corrupt. */
export function readRawAuth(): StoredAuth | null {
  const store = storage();
  if (!store) return null;
  try {
    const raw = store.getItem(AUTH_STORAGE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    return isStoredAuth(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

/** True when the stored (or provided) session has passed its expiry. */
export function isExpired(auth?: Pick<StoredAuth, "expiresAt"> | null): boolean {
  const entry = auth === undefined ? readRawAuth() : auth;
  if (!entry) return true;
  return entry.expiresAt <= Date.now();
}

/** Return the valid, non-expired session or null. */
export function getStoredAuth(): StoredAuth | null {
  const entry = readRawAuth();
  if (!entry || entry.expiresAt <= Date.now()) return null;
  return entry;
}

export function setStoredAuth(input: AuthInput): StoredAuth {
  const entry: StoredAuth = {
    token: input.token,
    email: input.email,
    name: input.name,
    expiresAt: input.expiresAt ?? Date.now() + AUTH_TTL_MS,
    ...(input.refreshToken ? { refreshToken: input.refreshToken } : {}),
    ...(input.role ? { role: input.role } : {}),
    ...(input.userId ? { userId: input.userId } : {}),
  };
  const store = storage();
  if (store) {
    try {
      store.setItem(AUTH_STORAGE_KEY, JSON.stringify(entry));
    } catch {
      // Quota/blocked storage: session stays in memory only.
    }
  }
  notifyAuthChange();
  return entry;
}

export function clearStoredAuth(): void {
  const store = storage();
  if (store) {
    try {
      store.removeItem(AUTH_STORAGE_KEY);
    } catch {
      // ignore
    }
  }
  notifyAuthChange();
}

function randomSuffix(): string {
  try {
    if (typeof globalThis.crypto?.randomUUID === "function") {
      return globalThis.crypto.randomUUID();
    }
    if (typeof globalThis.crypto?.getRandomValues === "function") {
      const bytes = new Uint8Array(16);
      globalThis.crypto.getRandomValues(bytes);
      return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    }
  } catch {
    // fall through
  }
  return `${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`;
}

function displayNameFromEmail(email: string): string {
  const local = email.split("@")[0] ?? email;
  const cleaned = local.replace(/[._-]+/g, " ").trim();
  if (!cleaned) return email;
  return cleaned.replace(/\b\w/g, (char) => char.toUpperCase());
}

/**
 * Issue a local-only demo session (offline snapshot mode only; never talks to the API).
 */
export function createStubAuth(email: string, password: string): StoredAuth {
  const normalized = email.trim().toLowerCase();
  void password;
  return setStoredAuth({
    token: `stub.${randomSuffix()}`,
    email: normalized,
    name: displayNameFromEmail(normalized),
    expiresAt: Date.now() + AUTH_TTL_MS,
  });
}
