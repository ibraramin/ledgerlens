import type {
  ApproveOut,
  AutoReconcileIn,
  AutoReconcileOut,
  DocumentDetail,
  DocumentHistory,
  DocumentList,
  DocumentListParams,
  DocumentPagesOut,
  DocumentTextOut,
  ExportIn,
  ExtractionPatch,
  FindingOut,
  FindingResolveIn,
  HealthOut,
  JobList,
  JobListParams,
  JobOut,
  JobReprocessOut,
  LlmProviderSettings,
  LlmProviderSettingsInput,
  LlmProviderTestInput,
  LlmProviderTestResult,
  ReadyOut,
  ReconciliationIn,
  ReconciliationList,
  ReconciliationListParams,
  ReconciliationOut,
  ReprocessFailedOut,
  ReprocessOut,
  RevalidateOut,
  SearchParams,
  SearchResponse,
  StatusOut,
  StatsOverview,
  StatsTimeseries,
  SystemInfo,
  TokenCreateIn,
  TokenCreatedOut,
  TokenListOut,
  UploadResponse,
} from "../types";
import { parseErrorEnvelope } from "../lib/api-error";
import { ensureAccessToken } from "../auth/session";
import { apiDownload, apiFetch, apiUrl, qs, type DownloadResult } from "./client";

const V1 = "/api/v1";

function jsonBody(body: unknown): string {
  return JSON.stringify(body);
}

// ---------------------------------------------------------------------------
// Documents
// ---------------------------------------------------------------------------

/**
 * Upload one or more files (multipart). Uses XMLHttpRequest so callers can show
 * real upload progress; resolves to the 202 UploadResponse.
 */
export async function uploadDocuments(
  files: File[],
  batchName?: string,
  onProgress?: (percent: number) => void,
): Promise<UploadResponse> {
  const token = await ensureAccessToken();
  if (typeof XMLHttpRequest === "undefined") {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    if (batchName?.trim()) form.append("batch_name", batchName.trim());
    const result = await apiFetch<UploadResponse>(`${V1}/documents`, {
      method: "POST",
      body: form,
    });
    onProgress?.(100);
    return result;
  }
  return new Promise<UploadResponse>((resolve, reject) => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    if (batchName?.trim()) form.append("batch_name", batchName.trim());

    const xhr = new XMLHttpRequest();
    xhr.open("POST", apiUrl(`${V1}/documents`));
    xhr.setRequestHeader("Accept", "application/json");
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    // Do NOT set Content-Type: the browser adds the multipart boundary.

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        onProgress?.(Math.round((event.loaded / event.total) * 100));
      }
    };
    xhr.onerror = () => {
      reject(
        parseErrorEnvelope(0, {
          error: {
            code: "NETWORK_ERROR",
            message:
              "The local service didn't respond. Check that it is running, then try again.",
          },
        }),
      );
    };
    xhr.onabort = () => {
      reject(
        parseErrorEnvelope(0, {
          error: { code: "NETWORK_ERROR", message: "The upload was cancelled." },
        }),
      );
    };
    xhr.onload = () => {
      let parsed: unknown = null;
      if (xhr.responseText) {
        try {
          parsed = JSON.parse(xhr.responseText) as unknown;
        } catch {
          parsed = xhr.responseText;
        }
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress?.(100);
        resolve((parsed ?? { documents: [], duplicates: [] }) as UploadResponse);
        return;
      }
      const error = parseErrorEnvelope(
        xhr.status,
        parsed && typeof parsed === "object"
          ? parsed
          : {
              error: {
                code: "HTTP_ERROR",
                message: `Request failed (HTTP ${xhr.status})`,
              },
            },
      );
      if (!error.requestId) error.requestId = xhr.getResponseHeader("X-Request-Id");
      reject(error);
    };
    xhr.send(form);
  });
}

export function listDocuments(params?: DocumentListParams): Promise<DocumentList> {
  return apiFetch<DocumentList>(`${V1}/documents${qs(params)}`);
}

export function getDocument(id: string): Promise<DocumentDetail> {
  return apiFetch<DocumentDetail>(`${V1}/documents/${encodeURIComponent(id)}`);
}

export function getDocumentStatus(id: string): Promise<StatusOut> {
  return apiFetch<StatusOut>(
    `${V1}/documents/${encodeURIComponent(id)}/status`,
  );
}

export function deleteDocument(id: string): Promise<void> {
  return apiFetch<void>(`${V1}/documents/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function getDocumentHistory(id: string): Promise<DocumentHistory> {
  return apiFetch<DocumentHistory>(
    `${V1}/documents/${encodeURIComponent(id)}/history`,
  );
}

export function getDocumentPages(id: string): Promise<DocumentPagesOut> {
  return apiFetch<DocumentPagesOut>(
    `${V1}/documents/${encodeURIComponent(id)}/pages`,
  );
}

export function getDocumentText(id: string): Promise<DocumentTextOut> {
  return apiFetch<DocumentTextOut>(
    `${V1}/documents/${encodeURIComponent(id)}/text`,
  );
}

export function documentFileUrl(id: string): string {
  return apiUrl(`${V1}/documents/${encodeURIComponent(id)}/file`);
}

export function pageImageUrl(id: string, pageNo: number, dpi?: number): string {
  const suffix = dpi ? `?dpi=${encodeURIComponent(String(dpi))}` : "";
  return apiUrl(
    `${V1}/documents/${encodeURIComponent(id)}/pages/${encodeURIComponent(String(pageNo))}/image${suffix}`,
  );
}

const ASSET_URL_CACHE_LIMIT = 50;
const assetUrlCache = new Map<string, Promise<string>>();

/**
 * Fetch a protected asset (original file / page image) with the Authorization
 * header and return a same-origin blob: URL — tokens never appear in URLs.
 */
export function fetchAssetUrl(rawUrl: string): Promise<string> {
  if (!rawUrl || rawUrl.startsWith("blob:") || rawUrl.startsWith("data:")) {
    return Promise.resolve(rawUrl);
  }
  const cached = assetUrlCache.get(rawUrl);
  if (cached) return cached;
  const pending = apiDownload(rawUrl)
    .then((result) => URL.createObjectURL(result.blob))
    .catch((error: unknown) => {
      assetUrlCache.delete(rawUrl);
      throw error;
    });
  if (assetUrlCache.size >= ASSET_URL_CACHE_LIMIT) {
    const oldest = assetUrlCache.keys().next().value;
    if (oldest !== undefined) assetUrlCache.delete(oldest);
  }
  assetUrlCache.set(rawUrl, pending);
  return pending;
}

// ---------------------------------------------------------------------------
// API tokens (Plan 6)
// ---------------------------------------------------------------------------

export function listTokens(): Promise<TokenListOut> {
  return apiFetch<TokenListOut>(`${V1}/tokens`);
}

export function createToken(body: TokenCreateIn): Promise<TokenCreatedOut> {
  return apiFetch<TokenCreatedOut>(`${V1}/tokens`, {
    method: "POST",
    body: jsonBody(body),
  });
}

export function revokeToken(id: string): Promise<void> {
  return apiFetch<void>(`${V1}/tokens/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

// ---------------------------------------------------------------------------
// Admin LLM provider settings (BYOK)
// ---------------------------------------------------------------------------

export function getLlmProviderSettings(): Promise<LlmProviderSettings> {
  return apiFetch<LlmProviderSettings>(`${V1}/admin/llm-provider`);
}

export function updateLlmProviderSettings(
  body: LlmProviderSettingsInput,
): Promise<LlmProviderSettings> {
  return apiFetch<LlmProviderSettings>(`${V1}/admin/llm-provider`, {
    method: "PUT",
    body: jsonBody(body),
  });
}

export function deleteLlmProviderSettings(): Promise<void> {
  return apiFetch<void>(`${V1}/admin/llm-provider`, {
    method: "DELETE",
  });
}

export function testLlmProviderSettings(
  body: LlmProviderTestInput,
): Promise<LlmProviderTestResult> {
  return apiFetch<LlmProviderTestResult>(`${V1}/admin/llm-provider/test`, {
    method: "POST",
    body: jsonBody(body),
  });
}

export function patchExtraction(
  id: string,
  body: ExtractionPatch,
): Promise<DocumentDetail> {
  return apiFetch<DocumentDetail>(
    `${V1}/documents/${encodeURIComponent(id)}/extraction`,
    { method: "PATCH", body: jsonBody(body) },
  );
}

export function revalidateDocument(id: string): Promise<RevalidateOut> {
  return apiFetch<RevalidateOut>(
    `${V1}/documents/${encodeURIComponent(id)}/revalidate`,
    { method: "POST" },
  );
}

export function reprocessDocument(id: string): Promise<ReprocessOut> {
  return apiFetch<ReprocessOut>(
    `${V1}/documents/${encodeURIComponent(id)}/reprocess`,
    { method: "POST" },
  );
}

export function approveDocument(id: string): Promise<ApproveOut> {
  return apiFetch<ApproveOut>(
    `${V1}/documents/${encodeURIComponent(id)}/approve`,
    { method: "POST" },
  );
}

export function resolveFinding(
  docId: string,
  findingId: number,
  body: FindingResolveIn,
): Promise<FindingOut> {
  return apiFetch<FindingOut>(
    `${V1}/documents/${encodeURIComponent(docId)}/findings/${encodeURIComponent(String(findingId))}/resolve`,
    { method: "POST", body: jsonBody(body) },
  );
}

// ---------------------------------------------------------------------------
// Search
// ---------------------------------------------------------------------------

export function searchDocuments(params: SearchParams): Promise<SearchResponse> {
  return apiFetch<SearchResponse>(`${V1}/search${qs(params)}`);
}

// ---------------------------------------------------------------------------
// Reconciliation
// ---------------------------------------------------------------------------

export function listReconciliations(
  params?: ReconciliationListParams,
): Promise<ReconciliationList> {
  return apiFetch<ReconciliationList>(`${V1}/reconciliations${qs(params)}`);
}

export function createReconciliation(
  body: ReconciliationIn,
): Promise<ReconciliationOut> {
  return apiFetch<ReconciliationOut>(`${V1}/reconciliations`, {
    method: "POST",
    body: jsonBody(body),
  });
}

export function autoReconcile(body?: AutoReconcileIn): Promise<AutoReconcileOut> {
  return apiFetch<AutoReconcileOut>(`${V1}/reconciliations/auto`, {
    method: "POST",
    body: jsonBody(body ?? {}),
  });
}

// ---------------------------------------------------------------------------
// Export
// ---------------------------------------------------------------------------

export function exportDocuments(body: ExportIn): Promise<DownloadResult> {
  return apiDownload(
    `${V1}/export`,
    { method: "POST", body: jsonBody(body), headers: { "Content-Type": "application/json" } },
    `ledgerlens-export.${body.format}`,
  );
}

// ---------------------------------------------------------------------------
// Stats
// ---------------------------------------------------------------------------

export function getStatsOverview(): Promise<StatsOverview> {
  return apiFetch<StatsOverview>(`${V1}/stats/overview`);
}

export function getStatsTimeseries(days = 30): Promise<StatsTimeseries> {
  return apiFetch<StatsTimeseries>(`${V1}/stats/timeseries${qs({ days })}`);
}

// ---------------------------------------------------------------------------
// Jobs
// ---------------------------------------------------------------------------

export function listJobs(params?: JobListParams): Promise<JobList> {
  return apiFetch<JobList>(`${V1}/jobs${qs(params)}`);
}

export function getJob(id: string): Promise<JobOut> {
  return apiFetch<JobOut>(`${V1}/jobs/${encodeURIComponent(id)}`);
}

export function reprocessJob(id: string): Promise<JobReprocessOut> {
  return apiFetch<JobReprocessOut>(
    `${V1}/jobs/${encodeURIComponent(id)}/reprocess`,
    { method: "POST" },
  );
}

export function reprocessFailedJobs(): Promise<ReprocessFailedOut> {
  return apiFetch<ReprocessFailedOut>(`${V1}/jobs/reprocess-failed`, {
    method: "POST",
  });
}

// ---------------------------------------------------------------------------
// Health & system
// ---------------------------------------------------------------------------

export function health(): Promise<HealthOut> {
  return apiFetch<HealthOut>("/health");
}

export async function ready(): Promise<ReadyOut> {
  let response: Response;
  try {
    response = await fetch(apiUrl("/ready"), {
      headers: { Accept: "application/json" },
    });
  } catch {
    throw parseErrorEnvelope(0, {
      error: {
        code: "NETWORK_ERROR",
        message:
          "The local service didn't respond. Check that it is running, then try again.",
      },
    });
  }
  let parsed: unknown = null;
  try {
    parsed = (await response.json()) as unknown;
  } catch {
    parsed = null;
  }
  // /ready answers 503 with a JSON readiness body; surface it instead of throwing.
  if (parsed && typeof parsed === "object" && "status" in parsed) {
    return parsed as ReadyOut;
  }
  if (!response.ok) {
    throw parseErrorEnvelope(response.status, parsed);
  }
  return { status: "ready", checks: {} };
}

export function getSystemInfo(): Promise<SystemInfo> {
  return apiFetch<SystemInfo>(`${V1}/system/info`);
}
