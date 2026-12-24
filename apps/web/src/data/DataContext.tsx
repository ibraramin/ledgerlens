import {
  createContext,
  useContext,
  useState,
  type ReactNode,
} from "react";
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
  TokenCreatedOut,
  TokenCreateIn,
  TokenListOut,
  UploadResponse,
} from "../types";
import { IS_DEMO } from "./mode";
import { createLiveApi } from "./liveApi";
import { createDemoApi } from "../demo";

export interface DownloadResult {
  blob: Blob;
  filename: string;
}

/**
 * Single data seam for the UI: live API client in normal mode, in-browser demo
 * store when VITE_DEMO=true. All methods resolve to the typed DTO directly.
 */
export interface LedgerApi {
  uploadDocuments(
    files: File[],
    batchName?: string,
    onProgress?: (percent: number) => void,
  ): Promise<UploadResponse>;
  listDocuments(params?: DocumentListParams): Promise<DocumentList>;
  getDocument(id: string): Promise<DocumentDetail>;
  getDocumentStatus(id: string): Promise<StatusOut>;
  getDocumentPages(id: string): Promise<DocumentPagesOut>;
  getDocumentText(id: string): Promise<DocumentTextOut>;
  getDocumentHistory(id: string): Promise<DocumentHistory>;
  patchExtraction(id: string, body: ExtractionPatch): Promise<DocumentDetail>;
  revalidateDocument(id: string): Promise<RevalidateOut>;
  reprocessDocument(id: string): Promise<ReprocessOut>;
  approveDocument(id: string): Promise<ApproveOut>;
  resolveFinding(
    docId: string,
    findingId: number,
    body: FindingResolveIn,
  ): Promise<FindingOut>;
  deleteDocument(id: string): Promise<void>;
  searchDocuments(params: SearchParams): Promise<SearchResponse>;
  listReconciliations(
    params?: ReconciliationListParams,
  ): Promise<ReconciliationList>;
  createReconciliation(body: ReconciliationIn): Promise<ReconciliationOut>;
  autoReconcile(body?: AutoReconcileIn): Promise<AutoReconcileOut>;
  exportDocuments(body: ExportIn): Promise<DownloadResult>;
  getStatsOverview(): Promise<StatsOverview>;
  getStatsTimeseries(days?: number): Promise<StatsTimeseries>;
  listJobs(params?: JobListParams): Promise<JobList>;
  getJob(id: string): Promise<JobOut>;
  reprocessJob(id: string): Promise<JobReprocessOut>;
  reprocessFailedJobs(): Promise<ReprocessFailedOut>;
  getSystemInfo(): Promise<SystemInfo>;
  health(): Promise<HealthOut>;
  ready(): Promise<ReadyOut>;
  documentFileUrl(id: string): string;
  pageImageUrl(id: string, pageNo: number, dpi?: number): string;
  /** Resolve a protected asset URL to a renderable URL (live: authenticated blob URL). */
  resolveAsset(url: string): Promise<string>;
  listTokens(): Promise<TokenListOut>;
  createToken(body: TokenCreateIn): Promise<TokenCreatedOut>;
  revokeToken(id: string): Promise<void>;
  getLlmProviderSettings(): Promise<LlmProviderSettings>;
  updateLlmProviderSettings(body: LlmProviderSettingsInput): Promise<LlmProviderSettings>;
  deleteLlmProviderSettings(): Promise<void>;
  testLlmProviderSettings(body: LlmProviderTestInput): Promise<LlmProviderTestResult>;
  /** Demo mode only: restore the seeded snapshot and clear local edits. */
  resetDemo(): Promise<void>;
}

const ApiContext = createContext<LedgerApi | null>(null);

export interface ApiProviderProps {
  children: ReactNode;
  /** Optional explicit implementation (tests / storybook). */
  api?: LedgerApi;
}

export function ApiProvider({ children, api }: ApiProviderProps) {
  const [client] = useState<LedgerApi>(
    () => api ?? (IS_DEMO ? createDemoApi() : createLiveApi()),
  );
  return <ApiContext.Provider value={client}>{children}</ApiContext.Provider>;
}

export function useApi(): LedgerApi {
  const ctx = useContext(ApiContext);
  if (!ctx) throw new Error("useApi must be used within an ApiProvider");
  return ctx;
}
