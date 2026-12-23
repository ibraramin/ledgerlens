import { ensureAccessToken, refreshAccessToken } from "../auth/session";
import { readRawAuth } from "../auth/tokenStore";
import { ApiError, parseErrorEnvelope } from "../lib/api-error";
import { API_BASE, apiUrl } from "./url";

export { API_BASE, apiUrl };

/**
 * Serialize query params, dropping undefined / null / empty-string values.
 * Booleans and numbers become their canonical query string form.
 */
export function qs(params?: object | null): string {
  if (!params) return "";
  const search = new URLSearchParams();
  for (const [key, raw] of Object.entries(params as Record<string, unknown>)) {
    if (raw === undefined || raw === null || raw === "") continue;
    if (Array.isArray(raw)) {
      for (const item of raw) {
        if (item === undefined || item === null || item === "") continue;
        search.append(key, String(item));
      }
      continue;
    }
    if (raw instanceof Date) {
      search.append(key, raw.toISOString().slice(0, 10));
      continue;
    }
    search.append(key, String(raw));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

function authHeaders(target: Headers, token?: string | null): void {
  if (token) target.set("Authorization", `Bearer ${token}`);
}

/**
 * Fetch wrapper that attaches a valid access token (refreshing first if expired)
 * and retries once after a single-flight refresh on 401.
 */
export async function authorizedFetch(
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const url = apiUrl(path);
  const token = await ensureAccessToken();
  const firstHeaders = new Headers(init.headers);
  authHeaders(firstHeaders, token);
  let response: Response;
  try {
    response = await fetch(url, { ...init, headers: firstHeaders });
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw networkError();
  }
  if (response.status === 401 && readRawAuth()?.refreshToken) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      const retryHeaders = new Headers(init.headers);
      authHeaders(retryHeaders, refreshed);
      try {
        response = await fetch(url, { ...init, headers: retryHeaders });
      } catch (error) {
        if (error instanceof ApiError) throw error;
        throw networkError();
      }
    }
  }
  return response;
}

function networkError(): ApiError {
  return new ApiError(
    "The local service didn't respond. Check that it is running, then try again.",
    { status: 0, code: "NETWORK_ERROR" },
  );
}

async function readErrorBody(response: Response): Promise<unknown> {
  try {
    const text = await response.text();
    if (!text) return null;
    try {
      return JSON.parse(text) as unknown;
    } catch {
      return text;
    }
  } catch {
    return null;
  }
}

async function throwFromResponse(response: Response): Promise<never> {
  const body = await readErrorBody(response);
  const error = parseErrorEnvelope(response.status, body);
  if (!error.requestId) {
    error.requestId = response.headers.get("X-Request-Id");
  }
  throw error;
}

/**
 * Typed JSON fetch wrapper.
 * - Adds `Authorization: Bearer <token>` when a valid session is stored.
 * - Never overrides FormData's multipart Content-Type.
 * - Parses the backend error envelope into `ApiError`.
 * - Maps network failures to `ApiError` status 0 / code `NETWORK_ERROR`.
 * - Returns `undefined` for 204 / empty bodies.
 */
export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  const body = init.body;
  const isFormData =
    typeof FormData !== "undefined" &&
    typeof body === "object" &&
    body instanceof FormData;
  if (body !== undefined && body !== null && !isFormData && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await authorizedFetch(path, { ...init, headers });

  if (!response.ok) {
    await throwFromResponse(response);
  }

  if (response.status === 204 || response.status === 205) {
    return undefined as T;
  }

  const contentType = response.headers.get("Content-Type") ?? "";
  if (contentType.includes("application/json")) {
    const text = await response.text();
    if (!text) return undefined as T;
    try {
      return JSON.parse(text) as T;
    } catch {
      throw new ApiError("The service returned an unreadable response.", {
        status: response.status,
        code: "INVALID_RESPONSE",
      });
    }
  }

  const text = await response.text();
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    return text as unknown as T;
  }
}

export interface DownloadResult {
  blob: Blob;
  filename: string;
}

/** Extract a filename from a Content-Disposition header (RFC 5987 aware). */
export function parseContentDisposition(header: string | null): string | null {
  if (!header) return null;
  const utf8 = /filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)/.exec(header);
  if (utf8?.[1]) {
    try {
      return decodeURIComponent(utf8[1].trim().replace(/^"|"$/g, ""));
    } catch {
      return utf8[1].trim().replace(/^"|"$/g, "");
    }
  }
  const plain = /filename\s*=\s*"?([^";]+)"?/.exec(header);
  if (plain?.[1]) return plain[1].trim();
  return null;
}

/** Fetch a binary/text download and return its blob + server-provided filename. */
export async function apiDownload(
  pathOrUrl: string,
  init: RequestInit = {},
  fallbackFilename = "download",
): Promise<DownloadResult> {
  const url = /^https?:\/\//i.test(pathOrUrl)
    ? pathOrUrl
    : pathOrUrl.startsWith("/") && API_BASE && pathOrUrl.startsWith(API_BASE)
      ? pathOrUrl
      : apiUrl(pathOrUrl);
  const headers = new Headers(init.headers);
  let response: Response;
  try {
    response = await authorizedFetch(url, { ...init, headers });
  } catch {
    throw networkError();
  }
  if (!response.ok) {
    await throwFromResponse(response);
  }
  const blob = await response.blob();
  const filename =
    parseContentDisposition(response.headers.get("Content-Disposition")) ??
    fallbackFilename;
  return { blob, filename };
}
