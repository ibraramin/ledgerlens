import type { ErrorEnvelope } from "../types";

export interface ApiErrorInit {
  status: number;
  code: string;
  details?: unknown;
  requestId?: string | null;
}

/** Normalized error thrown by the API client and demo store. */
export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;
  requestId: string | null;

  constructor(message: string, init: ApiErrorInit) {
    super(message);
    this.name = "ApiError";
    this.status = init.status;
    this.code = init.code;
    this.details = init.details;
    this.requestId = init.requestId ?? null;
    Object.setPrototypeOf(this, ApiError.prototype);
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readString(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

/**
 * Parse the backend `{ error: { code, message, details, request_id } }` envelope.
 * Tolerates FastAPI `detail`, plain text bodies and empty bodies.
 */
export function parseErrorEnvelope(status: number, body: unknown): ApiError {
  const fallbackMessage = `Request failed (HTTP ${status})`;
  let code = "HTTP_ERROR";
  let message: string | null = null;
  let details: unknown = null;
  let requestId: string | null = null;

  if (typeof body === "string") {
    const trimmed = body.trim();
    if (trimmed && trimmed.length <= 500 && !trimmed.startsWith("<")) {
      message = trimmed;
    }
  } else if (isRecord(body)) {
    const envelope = body as Partial<ErrorEnvelope> & Record<string, unknown>;
    const nested = isRecord(envelope.error) ? envelope.error : null;
    if (nested) {
      code = readString(nested.code) ?? code;
      message = readString(nested.message);
      details = nested.details ?? null;
      requestId = readString(nested.request_id);
    } else if (typeof envelope.detail === "string") {
      message = envelope.detail;
      code = "HTTP_ERROR";
    } else if (Array.isArray(envelope.detail)) {
      code = "VALIDATION_ERROR";
      const parts = envelope.detail
        .map((item) => {
          if (!isRecord(item)) return null;
          const loc = Array.isArray(item.loc) ? item.loc.join(".") : "";
          const msg = readString(item.msg);
          return msg ? (loc ? `${loc}: ${msg}` : msg) : null;
        })
        .filter((value): value is string => Boolean(value));
      message = parts.length > 0 ? parts.join("; ") : null;
      details = envelope.detail;
    } else {
      message = readString(envelope.message);
      details = envelope.details ?? null;
      requestId = readString(envelope.request_id);
    }
  }

  return new ApiError(message ?? fallbackMessage, {
    status,
    code,
    details,
    requestId,
  });
}

/** Human-readable message for any thrown value, keeping backend copy intact. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) {
    if (error.name === "AbortError") return "The request was cancelled.";
    return error.message || "Something went wrong. Try again.";
  }
  if (typeof error === "string" && error.trim()) return error;
  return "Something went wrong. Try again.";
}
