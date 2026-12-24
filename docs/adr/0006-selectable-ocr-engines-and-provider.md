# ADR-0006 — Selectable OCR engines and generic OpenAI-compatible LLM provider

**Status:** accepted (2026-12-24) · **Owner:** orchestrator

## Context
Post-release work on branch `feat/v1.1-provider-vision` evaluated whether specialist vision OCR
engines (GLM-OCR, PaddleOCR-VL) or cloud text LLMs would improve the low public-dataset extraction
accuracy measured in P7 (SROIE 0.203 deterministic / 0.621 hybrid exact; `docs/EVALUATION.md`).
ADR-0002 fixed local-first defaults (RapidOCR + local Qwen via llama.cpp) and explicitly kept a
provider-interface slot for non-default adapters. To run controlled ablations without hardwiring a
vendor into code, the product needed (a) interchangeable OCR engines behind the existing OCR seam,
with safe degradation when a remote engine fails, and (b) a provider that can target any
OpenAI-compatible endpoint/model by configuration. The second cloud provider used the Responses API,
which rejects the compact `field_refs` map schema (`additionalProperties` must be `false` on every
object) — a strict-schema variant was required.

## Decision
| Role | Default | Selectable options (env) | Where |
|---|---|---|---|
| OCR engine | `rapidocr` (local RapidOCR / PP-OCRv6 small ONNX, CPU) | `glm_ocr`, `paddleocr_vl` via `LL_OCR_ENGINE`; `LL_OCR_ENGINE_FALLBACK` defaults to `rapidocr` (explicitly blank disables per-page fallback); `LL_OCR_VLM_BASE_URL`, `LL_OCR_VLM_MODEL`, `LL_OCR_VLM_API_KEY` | `config.py` (`OCR_ENGINE_NAMES`, `normalize_ocr_engine*`), `ai/ocr_vlm.py`, `ai/ocr.py` |
| Text LLM | local Qwen3-4B-Instruct-2507 via llama.cpp (`LL_LLM_BASE_URL=http://127.0.0.1:8081/v1`, `LL_LLM_MODEL=qwen3-4b-instruct-2507`) | any OpenAI-compatible endpoint/model via `LL_LLM_BASE_URL`/`MODEL`/`API_KEY`; `LL_LLM_API_STYLE` = `chat_completions` (default) or `responses`; optional `LL_LLM_EXTRA_HEADERS` (JSON object) and `LL_LLM_SESSION_ID` (sent as `x-session-id`) | `config.py` (`LLM_API_STYLES`, `normalize_llm_api_style`, `parse_llm_extra_headers`), `ai/llm.py` (`OpenAICompatibleProvider`, `build_provider`) |
| Responses-API schema | — | `responses_strict_schema()` derives a strict variant: `additionalProperties: false` on every object and `field_refs` enumerated as the 13 scalar field-path properties (all required), replacing the open-ended map | `ai/schema.py`, used by `ai/llm.py` responses style and `eval/harness/vision_probe.py` |

- **Per-page fallback chain:** `ai/ocr.py::_run_ocr_pages_with_fallback` tries the primary engine;
  on timeout/error it retries the configured fallback (default `rapidocr`) for that page and records
  `engine_requested`, `engine_used`, `fallback`, `fallback_reason` in OCR quality metadata.
- **Remote engines** receive the rendered page PNG directly (no RapidOCR preprocessing or spawn
  pool), return plain OCR lines (`conf=None`), and support GLM-OCR over an OpenAI-compatible `/v1`
  chat endpoint or native Ollama `/api/chat` (chosen by whether the base URL ends in `/v1`);
  PaddleOCR-VL uses OpenAI-compatible chat completions. Cache identity includes engine, model,
  prompt version (`vlm-direct-v1`) and protocol.
- **Default stays local-first.** The RapidOCR default and the local Qwen default are unchanged;
  ADR-0002 is **not superseded** — this ADR extends it with explicit opt-in engine/provider choices.

## Alternatives considered
- Hardwire each vendor behind bespoke config/code paths: rejected — one generic OpenAI-compatible
  provider plus env selection covers both cloud models and local llama.cpp without vendor logic.
- Make a specialist VLM the default OCR engine: rejected for v1.1 — on the 145-doc comparison
  (SROIE 100 + 45 synthetic scans) RapidOCR scored highest (SROIE 0.2025 exact / 0.2152 F1;
  synthetic 0.9972 / 44-of-45 table exact) versus GLM-OCR (SROIE 0.1958 / 0.2022; synthetic
  0.4916 / 22-of-45) and PaddleOCR-VL (SROIE 0.0400 / 0.0675; synthetic 0.8663 / 2-of-45), and
  keeps spatial row/column geometry for the deterministic extractor; GLM-OCR and PaddleOCR-VL
  output prose/cell-per-line text that needs a layout pipeline to compete.
- Vendor-specific schema tweaks in the Responses path: rejected — a pure derivation of the existing
  schema keeps one source of truth.

## Consequences / risks
- Defaults remain fully offline; no cloud key is required. When a remote OCR engine or cloud LLM is
  configured, rendered page images or document text leave the machine — operators must opt in via
  env (disclosed in `docs/AI_DISCLOSURE.md`).
- Remote OCR engines do not expose token confidences (`conf=None`), so OCR quality scores lean on
  other components; their accuracy in the v1.1 ablation was lower than RapidOCR on the same docs.
- The v1.1 ablation is a single seed-42 run on public/synthetic documents only; raw artifacts live
  under `/var/tmp/opencode/v11/` (local-only, not committed). GLM-OCR still needs a page-layout
  treatment for tables/prose; Responses-style cloud output remained unreliable in this probe (see
  `docs/EVALUATION.md` v1.1 section and `docs/evidence/v11/RUNBOOK.md`).
- Adding a new OCR engine requires implementing `PageOcrEngine`, a cache identity and factory entry
  in `ai/ocr_vlm.py`; a new API style requires extending `normalize_llm_api_style` and provider
  payload/parsing in `ai/llm.py`.
