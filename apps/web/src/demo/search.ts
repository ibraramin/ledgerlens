/**
 * Demo lexical search: MiniSearch 7 over the snapshot chunks plus one
 * synthetic canonical chunk per document so corrected/edited fields
 * (supplier, invoice number, filename, doc type, total, currency) stay
 * findable after in-browser edits.
 */
import MiniSearch, { type SearchResult } from "minisearch";
import type { DemoState, DemoSearchChunk } from "./snapshot";

export const DEFAULT_SEARCH_LIMIT = 10;
export const MAX_SEARCH_LIMIT = 100;
export const RRF_K = 60;
const MAX_SNIPPET_CHARS = 160;

const QUERY_TERM_RE = /[A-Za-z0-9][A-Za-z0-9._/-]*/g;

/** Lowercase + collapse whitespace; preset lookup key. */
export function normalizeQuery(query: string): string {
  return (query ?? "").trim().toLowerCase().replace(/\s+/g, " ");
}

/** Port of backend `make_snippet`: ~160 chars centered on the first query term. */
export function makeSnippet(content: string, query: string, maxChars = MAX_SNIPPET_CHARS): string {
  const collapsed = (content ?? "").split(/\s+/).filter(Boolean).join(" ");
  if (!collapsed) return "";
  const terms: string[] = [];
  QUERY_TERM_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = QUERY_TERM_RE.exec(query ?? "")) !== null) {
    terms.push(match[0].toLowerCase());
  }
  if (!terms.length) {
    return collapsed.slice(0, maxChars) + (collapsed.length > maxChars ? "…" : "");
  }
  const lowered = collapsed.toLowerCase();
  let position = -1;
  for (const term of terms) {
    const found = lowered.indexOf(term);
    if (found >= 0 && (position < 0 || found < position)) position = found;
  }
  if (position < 0) {
    return collapsed.slice(0, maxChars) + (collapsed.length > maxChars ? "…" : "");
  }
  let start = Math.max(0, position - 80);
  let end = Math.min(collapsed.length, start + maxChars);
  if (end - start < maxChars) start = Math.max(0, end - maxChars);
  let snippet = collapsed.slice(start, end);
  if (start > 0) snippet = `…${snippet}`;
  if (end < collapsed.length) snippet = `${snippet}…`;
  return snippet;
}

export interface IndexedChunk {
  id: string;
  document_id: string;
  chunk_id: number;
  chunk_index: number;
  page_no: number;
  text: string;
  supplier: string;
  invoice_number: string;
  filename: string;
  doc_type: string;
}

export interface KeywordHit {
  document_id: string;
  chunk_id: number;
  chunk_index: number;
  page_no: number;
  text: string;
  score: number;
}

export interface DemoSearchIndex {
  mini: MiniSearch<IndexedChunk>;
  hitCount: number;
}

const INDEX_FIELDS = ["text", "supplier", "invoice_number", "filename", "doc_type"];
const STORE_FIELDS = ["document_id", "chunk_id", "chunk_index", "page_no", "text"];

function indexDoc(
  chunk: DemoSearchChunk,
  summary: DemoState["documents"][number],
  idSuffix = "",
): IndexedChunk {
  return {
    id: `${chunk.id}${idSuffix}`,
    document_id: chunk.document_id,
    chunk_id: chunk.id,
    chunk_index: chunk.chunk_index,
    page_no: chunk.page_no,
    text: chunk.text,
    supplier: summary.supplier_name ?? "",
    invoice_number: summary.invoice_number ?? "",
    filename: summary.filename ?? "",
    doc_type: summary.doc_type ?? "",
  };
}

/**
 * Build a fresh MiniSearch index from current state. Chunk text comes from
 * `state.chunks`; every live document also gets a synthetic canonical chunk
 * (chunk_index -1) built from its *current* summary fields.
 */
export function buildSearchIndex(state: DemoState): DemoSearchIndex {
  const docs = new Map(state.documents.map((doc) => [doc.id, doc]));
  const documentsToIndex: IndexedChunk[] = [];
  let syntheticId = 1_500_000_000;
  for (const chunk of state.chunks) {
    const summary = docs.get(chunk.document_id);
    if (!summary || !chunk.text.trim()) continue;
    documentsToIndex.push(indexDoc(chunk, summary));
  }
  const seenDocs = new Set<string>();
  for (const doc of state.documents) {
    if (seenDocs.has(doc.id)) continue;
    seenDocs.add(doc.id);
    const canonical = [
      doc.supplier_name ?? "",
      doc.invoice_number ?? "",
      doc.invoice_date ?? "",
      doc.filename,
      doc.doc_type ?? "",
      doc.currency ?? "",
      doc.total !== null && doc.total !== undefined ? String(doc.total) : "",
    ]
      .filter(Boolean)
      .join(" ");
    if (!canonical.trim()) continue;
    documentsToIndex.push({
      id: `syn:${doc.id}`,
      document_id: doc.id,
      chunk_id: syntheticId,
      chunk_index: -1,
      page_no: 1,
      text: canonical,
      supplier: doc.supplier_name ?? "",
      invoice_number: doc.invoice_number ?? "",
      filename: doc.filename ?? "",
      doc_type: doc.doc_type ?? "",
    });
    syntheticId += 1;
  }

  const mini = new MiniSearch<IndexedChunk>({
    fields: INDEX_FIELDS,
    storeFields: STORE_FIELDS,
    searchOptions: {
      prefix: true,
      fuzzy: 0.2,
      boost: { invoice_number: 2.4, supplier: 1.8, filename: 1.4, doc_type: 1.0, text: 1.0 },
    },
  });
  mini.addAll(documentsToIndex);
  return { mini, hitCount: documentsToIndex.length };
}

function isIndexedChunk(value: unknown): value is IndexedChunk {
  return typeof value === "object" && value !== null;
}

/** Run the MiniSearch keyword leg; hits sorted by score desc, chunk id asc. */
export function keywordSearch(index: DemoSearchIndex, query: string): KeywordHit[] {
  const raw: SearchResult[] = index.mini.search(query);
  const hits: KeywordHit[] = [];
  for (const result of raw) {
    if (!isIndexedChunk(result)) continue;
    hits.push({
      document_id: result.document_id,
      chunk_id: result.chunk_id,
      chunk_index: result.chunk_index,
      page_no: result.page_no,
      text: result.text ?? "",
      score: Number(result.score) || 0,
    });
  }
  hits.sort((a, b) => b.score - a.score || a.chunk_id - b.chunk_id);
  return hits;
}

/** Fuse two ranked hit lists with Reciprocal Rank Fusion (k = 60). */
export function rrfFuse(
  keyword: Array<{ key: string; score: number }>,
  semantic: Array<{ key: string; score: number; vector: number | null }>,
  k = RRF_K,
): Array<{ key: string; rrf: number; bm25: number | null; vector: number | null }> {
  const fused = new Map<string, { rrf: number; bm25: number | null; vector: number | null }>();
  keyword.forEach((hit, rank) => {
    const entry = fused.get(hit.key) ?? { rrf: 0, bm25: null, vector: null };
    entry.rrf += 1 / (k + rank + 1);
    entry.bm25 = hit.score;
    fused.set(hit.key, entry);
  });
  semantic.forEach((hit, rank) => {
    const entry = fused.get(hit.key) ?? { rrf: 0, bm25: null, vector: null };
    entry.rrf += 1 / (k + rank + 1);
    entry.vector = hit.vector;
    fused.set(hit.key, entry);
  });
  return Array.from(fused.entries())
    .map(([key, entry]) => ({ key, ...entry }))
    .sort((a, b) => b.rrf - a.rrf || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
}

export function encodeDemoCursor(offset: number): string {
  return `demo:${Math.max(0, Math.floor(offset))}`;
}

/** Returns the offset or null when the cursor is malformed. */
export function decodeDemoCursor(cursor: string | null | undefined): number | null {
  if (cursor === null || cursor === undefined || cursor === "") return 0;
  const match = /^demo:(\d+)$/.exec(cursor);
  if (!match) return null;
  const parsed = Number(match[1]);
  return Number.isSafeInteger(parsed) && parsed >= 0 ? parsed : null;
}
