import * as endpoints from "../api/endpoints";
import type { LedgerApi } from "./DataContext";

/**
 * Live implementation of LedgerApi backed by the FastAPI service
 * (see src/api/endpoints.ts). URL helpers resolve through VITE_API_BASE.
 */
export function createLiveApi(): LedgerApi {
  return {
    uploadDocuments: (files, batchName, onProgress) =>
      endpoints.uploadDocuments(files, batchName, onProgress),
    listDocuments: (params) => endpoints.listDocuments(params),
    getDocument: (id) => endpoints.getDocument(id),
    getDocumentStatus: (id) => endpoints.getDocumentStatus(id),
    getDocumentPages: (id) => endpoints.getDocumentPages(id),
    getDocumentText: (id) => endpoints.getDocumentText(id),
    getDocumentHistory: (id) => endpoints.getDocumentHistory(id),
    patchExtraction: (id, body) => endpoints.patchExtraction(id, body),
    revalidateDocument: (id) => endpoints.revalidateDocument(id),
    reprocessDocument: (id) => endpoints.reprocessDocument(id),
    approveDocument: (id) => endpoints.approveDocument(id),
    resolveFinding: (docId, findingId, body) =>
      endpoints.resolveFinding(docId, findingId, body),
    deleteDocument: (id) => endpoints.deleteDocument(id),
    searchDocuments: (params) => endpoints.searchDocuments(params),
    listReconciliations: (params) => endpoints.listReconciliations(params),
    createReconciliation: (body) => endpoints.createReconciliation(body),
    autoReconcile: (body) => endpoints.autoReconcile(body),
    exportDocuments: (body) => endpoints.exportDocuments(body),
    getStatsOverview: () => endpoints.getStatsOverview(),
    getStatsTimeseries: (days) => endpoints.getStatsTimeseries(days),
    listJobs: (params) => endpoints.listJobs(params),
    getJob: (id) => endpoints.getJob(id),
    reprocessJob: (id) => endpoints.reprocessJob(id),
    reprocessFailedJobs: () => endpoints.reprocessFailedJobs(),
    getSystemInfo: () => endpoints.getSystemInfo(),
    health: () => endpoints.health(),
    ready: () => endpoints.ready(),
    documentFileUrl: (id) => endpoints.documentFileUrl(id),
    pageImageUrl: (id, pageNo, dpi) => endpoints.pageImageUrl(id, pageNo, dpi),
    resolveAsset: (url) => endpoints.fetchAssetUrl(url),
    listTokens: () => endpoints.listTokens(),
    createToken: (body) => endpoints.createToken(body),
    revokeToken: (id) => endpoints.revokeToken(id),
    getLlmProviderSettings: () => endpoints.getLlmProviderSettings(),
    updateLlmProviderSettings: (body) => endpoints.updateLlmProviderSettings(body),
    deleteLlmProviderSettings: () => endpoints.deleteLlmProviderSettings(),
    testLlmProviderSettings: (body) => endpoints.testLlmProviderSettings(body),
    resetDemo: () =>
      Promise.reject(new Error("Reset is only available in demo mode")),
  };
}
