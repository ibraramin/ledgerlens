import type { LedgerApi } from "../data/DataContext";
import { APP_BASE } from "../data/mode";
import { createDemoApiFromSnapshot } from "./api";
import type { DemoSnapshot } from "./snapshot";

export { createDemoApiFromSnapshot, type DemoApiOptions } from "./api";
export { DEMO_STATE_KEY } from "./snapshot";
export type { DemoSnapshot, DemoState } from "./snapshot";

/**
 * Demo-mode `LedgerApi` factory (called synchronously by ApiProvider when
 * `VITE_DEMO=true`). The snapshot is fetched lazily on the first method call so
 * a missing/broken snapshot rejects with a plain Error the pages can show in an
 * ErrorState — construction itself never throws.
 */
let snapshotPromise: Promise<DemoSnapshot> | null = null;
let apiPromise: Promise<LedgerApi> | null = null;
let resolvedApi: LedgerApi | null = null;

function loadSnapshot(): Promise<DemoSnapshot> {
  if (!snapshotPromise) {
    snapshotPromise = (async () => {
      try {
        const response = await fetch(`${APP_BASE}demo/snapshot.json`, {
          headers: { Accept: "application/json" },
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = (await response.json()) as DemoSnapshot;
        if (
          !data ||
          data.version !== 1 ||
          !Array.isArray(data.documents) ||
          typeof data.details !== "object" ||
          !data.details ||
          typeof data.texts !== "object" ||
          !data.texts ||
          typeof data.histories !== "object" ||
          !data.histories ||
          typeof data.system_info !== "object" ||
          !data.system_info ||
          typeof data.stats_overview !== "object" ||
          !data.stats_overview ||
          typeof data.stats_timeseries !== "object" ||
          !data.stats_timeseries ||
          !Array.isArray(data.search_chunks)
        ) {
          throw new Error("Invalid demo snapshot");
        }
        return data;
      } catch (error) {
        // Allow a later retry (e.g. Reset after a transient network error).
        snapshotPromise = null;
        apiPromise = null;
        resolvedApi = null;
        console.error("Demo snapshot failed to load", error);
        throw new Error("Could not load the demo snapshot.");
      }
    })();
  }
  return snapshotPromise;
}

function getApi(): Promise<LedgerApi> {
  if (!apiPromise) {
    apiPromise = loadSnapshot()
      .then((snapshot) => {
        resolvedApi = createDemoApiFromSnapshot(snapshot);
        return resolvedApi;
      })
      .catch((error: unknown) => {
        apiPromise = null;
        resolvedApi = null;
        throw error instanceof Error ? error : new Error("Could not load the demo snapshot.");
      });
  }
  return apiPromise;
}

export function createDemoApi(): LedgerApi {
  return {
    uploadDocuments: async (files, batchName, onProgress) =>
      (await getApi()).uploadDocuments(files, batchName, onProgress),
    listDocuments: async (params) => (await getApi()).listDocuments(params),
    getDocument: async (id) => (await getApi()).getDocument(id),
    getDocumentStatus: async (id) => (await getApi()).getDocumentStatus(id),
    getDocumentPages: async (id) => (await getApi()).getDocumentPages(id),
    getDocumentText: async (id) => (await getApi()).getDocumentText(id),
    getDocumentHistory: async (id) => (await getApi()).getDocumentHistory(id),
    patchExtraction: async (id, body) => (await getApi()).patchExtraction(id, body),
    revalidateDocument: async (id) => (await getApi()).revalidateDocument(id),
    reprocessDocument: async (id) => (await getApi()).reprocessDocument(id),
    approveDocument: async (id) => (await getApi()).approveDocument(id),
    resolveFinding: async (docId, findingId, body) =>
      (await getApi()).resolveFinding(docId, findingId, body),
    deleteDocument: async (id) => (await getApi()).deleteDocument(id),
    searchDocuments: async (params) => (await getApi()).searchDocuments(params),
    listReconciliations: async (params) => (await getApi()).listReconciliations(params),
    createReconciliation: async (body) => (await getApi()).createReconciliation(body),
    autoReconcile: async (body) => (await getApi()).autoReconcile(body),
    exportDocuments: async (body) => (await getApi()).exportDocuments(body),
    getStatsOverview: async () => (await getApi()).getStatsOverview(),
    getStatsTimeseries: async (days) => (await getApi()).getStatsTimeseries(days),
    listJobs: async (params) => (await getApi()).listJobs(params),
    getJob: async (id) => (await getApi()).getJob(id),
    reprocessJob: async (id) => (await getApi()).reprocessJob(id),
    reprocessFailedJobs: async () => (await getApi()).reprocessFailedJobs(),
    getSystemInfo: async () => (await getApi()).getSystemInfo(),
    health: async () => (await getApi()).health(),
    ready: async () => (await getApi()).ready(),
    documentFileUrl: (id) => (resolvedApi ? resolvedApi.documentFileUrl(id) : ""),
    pageImageUrl: (id, pageNo, dpi) =>
      resolvedApi ? resolvedApi.pageImageUrl(id, pageNo, dpi) : "",
    resolveAsset: async (url) => (await getApi()).resolveAsset(url),
    listTokens: async () => (await getApi()).listTokens(),
    createToken: async (body) => (await getApi()).createToken(body),
    revokeToken: async (id) => (await getApi()).revokeToken(id),
    getLlmProviderSettings: async () => (await getApi()).getLlmProviderSettings(),
    updateLlmProviderSettings: async (body) =>
      (await getApi()).updateLlmProviderSettings(body),
    deleteLlmProviderSettings: async () => (await getApi()).deleteLlmProviderSettings(),
    testLlmProviderSettings: async (body) => (await getApi()).testLlmProviderSettings(body),
    resetDemo: async () => {
      const api = await getApi();
      await api.resetDemo();
    },
  };
}
