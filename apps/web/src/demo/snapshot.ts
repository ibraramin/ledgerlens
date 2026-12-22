/**
 * Demo snapshot schema (Plan 5, ADR-0004).
 *
 * `scripts/build_demo_snapshot.py` writes `apps/web/public/demo/snapshot.json`
 * in exactly this shape from the real backend (plus relative asset paths for
 * page images / original files). The in-browser demo store clones this snapshot
 * into a mutable `DemoState`, persists that state to localStorage and answers
 * every `LedgerApi` method from it.
 */
import type {
  AutoReconcileOut,
  DocumentDetail,
  DocumentHistory,
  DocumentPagesOut,
  DocumentSummary,
  DocumentTextOut,
  JobOut,
  ReconciliationOut,
  SearchItem,
  StatsOverview,
  StatsTimeseries,
  SystemInfo,
} from "../types";

/** One indexed text chunk (built by the snapshot script from page text). */
export interface DemoSearchChunk {
  id: number;
  document_id: string;
  chunk_index: number;
  page_no: number;
  text: string;
}

/**
 * Precomputed semantic / hybrid answers from the real backend for a curated
 * query set. Keys are normalized queries (lowercase, collapsed whitespace).
 */
export interface DemoSearchPresets {
  semantic: Record<string, SearchItem[]>;
  hybrid: Record<string, SearchItem[]>;
}

export interface DemoSnapshot {
  version: 1;
  generated_at: string;
  documents: DocumentSummary[];
  details: Record<string, DocumentDetail>;
  pages: Record<string, DocumentPagesOut>;
  texts: Record<string, DocumentTextOut>;
  histories: Record<string, DocumentHistory>;
  /** document id -> relative asset path, e.g. "files/<id>.pdf". */
  files?: Record<string, string>;
  /** document id -> page_no (string key) -> relative asset path. */
  page_images?: Record<string, Record<string, string>>;
  system_info: SystemInfo;
  stats_overview: StatsOverview;
  stats_timeseries: StatsTimeseries;
  reconciliations: ReconciliationOut[];
  reconciliations_auto?: AutoReconcileOut;
  jobs: JobOut[];
  search_chunks: DemoSearchChunk[];
  search_presets: DemoSearchPresets;
  notice?: string;
}

/** Simulation record for an in-flight upload / reprocess (deterministic, elapsed-based). */
export interface DemoSim {
  document_id: string;
  job_id: string;
  kind: "process" | "reprocess";
  /** Epoch ms when the document entered "queued". */
  started_at: number;
  /** Total simulated duration in ms (queue delay included). */
  duration_ms: number;
  outcome: "complete" | "fail";
  error_code: string | null;
  error_message: string | null;
  filename: string;
  extension: string;
  size_bytes: number;
  /** Sequence used to build synthetic invoice numbers / ids for uploads. */
  seq: number;
}

export interface DemoCounters {
  finding: number;
  event: number;
  job: number;
  reconciliation: number;
  document: number;
  chunk: number;
  batch: number;
}

/** Mutable demo state persisted under localStorage key `ledgerlens.demo.v1`. */
export interface DemoState {
  version: 1;
  documents: DocumentSummary[];
  details: Record<string, DocumentDetail>;
  pages: Record<string, DocumentPagesOut>;
  texts: Record<string, DocumentTextOut>;
  histories: Record<string, DocumentHistory>;
  reconciliations: ReconciliationOut[];
  jobs: JobOut[];
  chunks: DemoSearchChunk[];
  sims: Record<string, DemoSim>;
  counters: DemoCounters;
  /** Upload fingerprint ("name|size|lastModified") -> document id (in-session dedupe). */
  upload_keys: Record<string, string>;
  /** batch label -> synthetic batch id created by demo uploads. */
  batches: Record<string, string>;
}

export const DEMO_STATE_KEY = "ledgerlens.demo.v1";
export const DEMO_STATE_VERSION = 1;
