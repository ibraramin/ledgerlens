import { describe, expect, it } from "vitest";
import type { SystemInfo } from "../../types";
import { displayModeLabel, flattenSystemInfo } from "./helpers";

const info: SystemInfo = {
  version: "0.2.0",
  environment: "development",
  extraction_mode: "auto",
  llm_model: "qwen3-4b-instruct-2507",
  llm: {
    provider: "openai_compatible",
    model: "qwen3-4b-instruct-2507",
    api_style: "chat_completions",
    endpoint_host: "127.0.0.1",
  },
  embeddings: { provider: "fastembed", model: "google/embeddinggemma-300m", dim: 768 },
  reranker: { provider: "fastembed", model: "BAAI/bge-reranker-base" },
  search_limits: {
    default_limit: 20,
    max_limit: 100,
    candidate_limit: 500,
    rrf_k: 60,
    rerank_top_k: 25,
  },
  validation_thresholds: {
    abs_tol: 0.02,
    rel_tol: 0.001,
    low_confidence: 0.7,
    low_ocr_quality: 0.6,
    low_ocr_mean_conf: 0.55,
  },
  upload_limits: { max_upload_mb: 100, max_files_per_request: 50, max_pdf_pages: 1000 },
  render_limits: {
    max_image_pixels: 80000000,
    ocr_render_dpi: 200,
    ocr_max_render_pixels: 40000000,
    page_image_default_dpi: 110,
    page_image_max_dpi: 200,
  },
  auth: { enabled: false, note: "JWT/API tokens land in Plan 6" },
};

function rowValue(groups: ReturnType<typeof flattenSystemInfo>, key: string): string | undefined {
  for (const group of groups) {
    const row = group.rows.find((candidate) => candidate.key === key);
    if (row) return row.value;
  }
  return undefined;
}

describe("flattenSystemInfo", () => {
  const groups = flattenSystemInfo(info);

  it("groups rows in a stable order with titles", () => {
    expect(groups.map((group) => group.id)).toEqual([
      "runtime",
      "models",
      "search_limits",
      "validation_thresholds",
      "upload_limits",
      "render_limits",
    ]);
    expect(groups.map((group) => group.title)).toEqual([
      "Runtime",
      "Models",
      "Search limits",
      "Validation thresholds",
      "Upload limits",
      "Rendering limits",
    ]);
  });

  it("formats runtime and model rows with monospace for identifiers", () => {
    expect(rowValue(groups, "version")).toBe("0.2.0");
    expect(rowValue(groups, "environment")).toBe("development");
    expect(rowValue(groups, "extraction_mode")).toBe("auto");
    expect(rowValue(groups, "llm_model")).toBe("qwen3-4b-instruct-2507");
    expect(rowValue(groups, "llm_api_style")).toBe("chat_completions");
    expect(rowValue(groups, "llm_endpoint_host")).toBe("127.0.0.1");
    expect(rowValue(groups, "embeddings")).toBe("fastembed · google/embeddinggemma-300m · 768 dimensions");
    expect(rowValue(groups, "reranker")).toBe("fastembed · BAAI/bge-reranker-base");
    const models = groups.find((group) => group.id === "models");
    expect(models?.rows.every((row) => row.mono)).toBe(true);
  });

  it("formats limits and thresholds for humans", () => {
    expect(rowValue(groups, "max_limit")).toBe("100");
    expect(rowValue(groups, "candidate_limit")).toBe("500");
    expect(rowValue(groups, "rrf_k")).toBe("60");
    expect(rowValue(groups, "rerank_top_k")).toBe("25");
    expect(rowValue(groups, "abs_tol")).toBe("0.02");
    expect(rowValue(groups, "rel_tol")).toBe("0.001");
    expect(rowValue(groups, "low_confidence")).toBe("70%");
    expect(rowValue(groups, "low_ocr_quality")).toBe("60%");
    expect(rowValue(groups, "low_ocr_mean_conf")).toBe("55%");
    expect(rowValue(groups, "max_upload_mb")).toBe("100 MB");
    expect(rowValue(groups, "max_files_per_request")).toBe("50");
    expect(rowValue(groups, "max_pdf_pages")).toBe("1,000");
    expect(rowValue(groups, "max_image_pixels")).toBe("80,000,000");
    expect(rowValue(groups, "ocr_render_dpi")).toBe("200 DPI");
    expect(rowValue(groups, "page_image_default_dpi")).toBe("110 DPI");
    expect(rowValue(groups, "page_image_max_dpi")).toBe("200 DPI");
  });

  it("omits LLM provider detail rows when info.llm is absent", () => {
    const withoutLlm: SystemInfo = { ...info };
    delete withoutLlm.llm;
    const rows = flattenSystemInfo(withoutLlm).find((group) => group.id === "models")?.rows;
    expect(rows?.some((row) => row.key === "llm_api_style")).toBe(false);
    expect(rows?.some((row) => row.key === "llm_endpoint_host")).toBe(false);
  });

  it("has a label for every row", () => {
    for (const group of groups) {
      expect(group.rows.length).toBeGreaterThan(0);
      for (const row of group.rows) {
        expect(row.label.trim().length).toBeGreaterThan(0);
        expect(row.value.trim().length).toBeGreaterThan(0);
      }
    }
  });
});

describe("displayModeLabel", () => {
  it("describes live and demo data sources", () => {
    expect(displayModeLabel(false)).toBe("Live API");
    expect(displayModeLabel(true)).toBe("Snapshot demo (VITE_DEMO)");
  });
});
