/**
 * Real auth session handling: login, refresh rotation, logout (live mode).
 *
 * - `ensureAccessToken()` returns a valid access token, refreshing with the stored
 *   refresh token when the access token has expired.
 * - Refresh calls are single-flight so parallel 401s trigger one rotation.
 * - Tokens live in localStorage (`ledgerlens.auth.v1`) with an explicit expiry.
 */
import { apiUrl } from "../api/url";
import {
  clearStoredAuth,
  getStoredAuth,
  readRawAuth,
  setStoredAuth,
  type StoredAuth,
} from "./tokenStore";

export interface TokenUser {
  id: string;
  email: string;
  display_name: string | null;
  role: string;
}

export interface TokenPairResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  refresh_expires_in: number;
  user: TokenUser;
}

function displayNameFor(user: TokenUser): string {
  if (user.display_name && user.display_name.trim()) return user.display_name.trim();
  const local = user.email.split("@")[0] ?? user.email;
  return local.replace(/[._-]+/g, " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function storePair(pair: TokenPairResponse): StoredAuth {
  return setStoredAuth({
    token: pair.access_token,
    refreshToken: pair.refresh_token,
    email: pair.user.email,
    name: displayNameFor(pair.user),
    role: pair.user.role,
    userId: pair.user.id,
    expiresAt: Date.now() + Math.max(1, pair.expires_in) * 1000,
  });
}

async function readErrorMessage(response: Response, fallback: string): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (
      body &&
      typeof body === "object" &&
      "error" in body &&
      typeof (body as { error?: { message?: unknown } }).error?.message === "string"
    ) {
      return (body as { error: { message: string } }).error.message;
    }
  } catch {
    // fall through
  }
  return fallback;
}

export async function loginRequest(email: string, password: string): Promise<StoredAuth> {
  let response: Response;
  try {
    response = await fetch(apiUrl("/api/v1/auth/login"), {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ email: email.trim(), password }),
    });
  } catch {
    throw new Error(
      "The local service didn't respond. Check that it is running, then try again.",
    );
  }
  if (!response.ok) {
    const fallback =
      response.status === 401
        ? "Invalid email or password."
        : `Sign-in failed (HTTP ${response.status}). Try again.`;
    throw new Error(await readErrorMessage(response, fallback));
  }
  const pair = (await response.json()) as TokenPairResponse;
  return storePair(pair);
}

let refreshInFlight: Promise<string | null> | null = null;

/** Single-flight refresh using the stored refresh token; clears session on failure. */
export function refreshAccessToken(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = (async () => {
    const raw = readRawAuth();
    if (!raw?.refreshToken) {
      return null;
    }
    try {
      const response = await fetch(apiUrl("/api/v1/auth/refresh"), {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ refresh_token: raw.refreshToken }),
      });
      if (!response.ok) {
        // Cross-tab safety: if another tab rotated the refresh token while we were
        // in flight, adopt its fresh session instead of wiping the shared storage.
        const latest = getStoredAuth();
        if (latest && latest.refreshToken && latest.refreshToken !== raw.refreshToken) {
          return latest.token;
        }
        if (readRawAuth()?.refreshToken === raw.refreshToken) {
          clearStoredAuth();
        }
        return null;
      }
      const pair = (await response.json()) as TokenPairResponse;
      return storePair(pair).token;
    } catch {
      return null;
    }
  })().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

/** Valid access token, or null after attempting a refresh for an expired session. */
export async function ensureAccessToken(): Promise<string | null> {
  const current = getStoredAuth();
  if (current) return current.token;
  if (readRawAuth()?.refreshToken) {
    return refreshAccessToken();
  }
  return null;
}

/** Best-effort server-side revocation; clears the browser session synchronously. */
export function logoutRequest(): void {
  const raw = readRawAuth();
  const token = getStoredAuth()?.token ?? raw?.token ?? null;
  clearStoredAuth();
  if (!token && !raw?.refreshToken) return;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  void fetch(apiUrl("/api/v1/auth/logout"), {
    method: "POST",
    headers,
    body: JSON.stringify({ refresh_token: raw?.refreshToken ?? null }),
  }).catch(() => undefined);
}
