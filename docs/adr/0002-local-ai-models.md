# ADR-0002 — Local-first AI stack (no API keys)

**Status:** accepted (2026-12-22) · **Owner:** orchestrator

## Context
No cloud keys/budget; fully offline after one-time model download; 4 GB VRAM, 16-core CPU, 14 GB RAM;
must extract invoices with line items, survive degraded scans, and guarantee no invented values.
Research (Dec 2026) verified model availability on HF/GitHub.

## Decision
| Role | Primary | Fallback |
|---|---|---|
| OCR | RapidOCR (`rapidocr` pip, onnxruntime CPU, PP-OCRv6 small ONNX, no system deps) | PP-OCRv5 mobile ONNX |
| Text/layout (digital) | PyMuPDF (text blocks + tables) | pdfplumber |
| LLM extraction | **Qwen3-4B-Instruct-2507 Q4_K_M** GGUF (`unsloth/Qwen3-4B-Instruct-2507-GGUF`, 2.5 GB) served by **llama.cpp** prebuilt CUDA release (`llama-server`, OpenAI-compatible `/v1/chat/completions`, `response_format: json_schema`, `--jinja`, `-ngl 99`, `-c 4096`, `-fa on`, KV q8_0) | Phi-4-mini-instruct / Gemma-3-4b Q4; `-ngl` reduced if OOM |
| Embeddings | embeddinggemma-300m via `fastembed` ONNX (768d, MRL-friendly) | bge-small-en-v1.5 (384d, 67 MB) |
| Reranker | bge-reranker-base cross-encoder via fastembed `TextCrossEncoder` (top 25 only) | ms-marco-MiniLM-L-6-v2 |
| Extraction safety | deterministic tier always runs; LLM only fills/validates; JSON-schema grammar; T=0; untrusted-data delimiters; versioned prompts | — |

All behind provider interfaces (`ai/ocr.py`, `ai/llm.py`, `ai/embeddings.py`, `ai/rerank.py`) with env
config (`LLM_BASE_URL`, `LLM_MODEL`, `OCR_ENGINE`, ...), plus a no-op/cloud adapter slot (Tier C).
Model downloads via `scripts/setup_models.sh` (sha256-checked, idempotent, not in git).
llama-server runs **host-native** (CUDA) by default; compose `llm` profile optional/CPU-capable.

## Alternatives considered
- Tesseract 5: needs system package/sudo, weaker on degraded invoices; Docling: strong structure but
  Torch-heavy (~11 s/page) — not primary. Surya/PaddleOCR full: heavier, VRAM-hungry.
- Ollama: convenient but extra daemon/layer; llama.cpp release binary is explicit and tunable.
- Larger LLM (7B/8B Q4 ≈ 4.5 GB) wouldn't fit 4 GB VRAM.
- Cloud LLM APIs: unavailable (no keys) and would break offline requirement.

## Consequences / risks
- 4B model accuracy on messy OCR text is the **weakest assumption** of the project → measured in P7;
  mitigated by deterministic-first fusion + schema constraints + fallback weights.
- Install-time re-verification (P2/P3): RapidOCR package API, llama.cpp release asset names, GGUF repo.
- GPU-in-Docker not assumed; if `nvidia-smi` fails in container, LLM stays on host.
