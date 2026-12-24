import type { SystemInfo } from "../../types";
import { fmtNumber, fmtPercent } from "../../lib/format";

export interface SystemInfoRow {
  key: string;
  label: string;
  value: string;
  /** Use a monospace face for model names, IDs and versions. */
  mono?: boolean;
}

export interface SystemInfoGroup {
  id: string;
  title: string;
  rows: SystemInfoRow[];
}

/** Flatten the read-only SystemInfo payload into labelled, grouped rows for display. */
export function flattenSystemInfo(info: SystemInfo): SystemInfoGroup[] {
  const { embeddings, reranker, search_limits, validation_thresholds, upload_limits, render_limits } = info;
  return [
    {
      id: "runtime",
      title: "Runtime",
      rows: [
        { key: "version", label: "Version", value: info.version, mono: true },
        { key: "environment", label: "Environment", value: info.environment },
        { key: "extraction_mode", label: "Extraction mode", value: info.extraction_mode },
      ],
    },
    {
      id: "models",
      title: "Models",
      rows: [
        { key: "llm_model", label: "LLM model", value: info.llm_model, mono: true },
        ...(info.llm
          ? [
              {
                key: "llm_api_style",
                label: "LLM API style",
                value: info.llm.api_style,
                mono: true,
              },
              {
                key: "llm_endpoint_host",
                label: "LLM endpoint host",
                value: info.llm.endpoint_host,
                mono: true,
              },
            ]
          : []),
        {
          key: "embeddings",
          label: "Embeddings",
          value: `${embeddings.provider} · ${embeddings.model} · ${fmtNumber(embeddings.dim)} dimensions`,
          mono: true,
        },
        {
          key: "reranker",
          label: "Reranker",
          value: `${reranker.provider} · ${reranker.model}`,
          mono: true,
        },
      ],
    },
    {
      id: "search_limits",
      title: "Search limits",
      rows: [
        {
          key: "default_limit",
          label: "Default results per search",
          value: fmtNumber(search_limits.default_limit),
        },
        {
          key: "max_limit",
          label: "Maximum results per search",
          value: fmtNumber(search_limits.max_limit),
        },
        {
          key: "candidate_limit",
          label: "Candidates per signal",
          value: fmtNumber(search_limits.candidate_limit),
        },
        { key: "rrf_k", label: "Rank fusion constant (k)", value: fmtNumber(search_limits.rrf_k) },
        {
          key: "rerank_top_k",
          label: "Results reranked",
          value: fmtNumber(search_limits.rerank_top_k),
        },
      ],
    },
    {
      id: "validation_thresholds",
      title: "Validation thresholds",
      rows: [
        {
          key: "abs_tol",
          label: "Absolute tolerance",
          value: fmtNumber(validation_thresholds.abs_tol),
        },
        {
          key: "rel_tol",
          label: "Relative tolerance",
          value: fmtNumber(validation_thresholds.rel_tol),
        },
        {
          key: "low_confidence",
          label: "Low-confidence threshold",
          value: fmtPercent(validation_thresholds.low_confidence),
        },
        {
          key: "low_ocr_quality",
          label: "Low scan quality threshold",
          value: fmtPercent(validation_thresholds.low_ocr_quality),
        },
        {
          key: "low_ocr_mean_conf",
          label: "Low OCR confidence threshold",
          value: fmtPercent(validation_thresholds.low_ocr_mean_conf),
        },
      ],
    },
    {
      id: "upload_limits",
      title: "Upload limits",
      rows: [
        {
          key: "max_upload_mb",
          label: "Maximum file size",
          value: `${fmtNumber(upload_limits.max_upload_mb)} MB`,
        },
        {
          key: "max_files_per_request",
          label: "Maximum files per upload",
          value: fmtNumber(upload_limits.max_files_per_request),
        },
        {
          key: "max_pdf_pages",
          label: "Maximum PDF pages",
          value: fmtNumber(upload_limits.max_pdf_pages),
        },
      ],
    },
    {
      id: "render_limits",
      title: "Rendering limits",
      rows: [
        {
          key: "max_image_pixels",
          label: "Maximum image pixels",
          value: fmtNumber(render_limits.max_image_pixels),
        },
        {
          key: "ocr_render_dpi",
          label: "OCR render DPI",
          value: `${fmtNumber(render_limits.ocr_render_dpi)} DPI`,
        },
        {
          key: "ocr_max_render_pixels",
          label: "Maximum OCR render pixels",
          value: fmtNumber(render_limits.ocr_max_render_pixels),
        },
        {
          key: "page_image_default_dpi",
          label: "Page image default DPI",
          value: `${fmtNumber(render_limits.page_image_default_dpi)} DPI`,
        },
        {
          key: "page_image_max_dpi",
          label: "Page image maximum DPI",
          value: `${fmtNumber(render_limits.page_image_max_dpi)} DPI`,
        },
      ],
    },
  ];
}

/** Data source wording shared by Settings and session info. */
export function displayModeLabel(isDemo: boolean): string {
  return isDemo ? "Snapshot demo (VITE_DEMO)" : "Live API";
}
