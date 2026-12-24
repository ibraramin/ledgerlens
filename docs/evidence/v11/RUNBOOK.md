# v1.1 Evaluation Runbook (prep — no benchmark results yet)

Status: **harness prepared, passes not yet executed** (no cloud calls, no GPU/model
servers, no full runs were part of this prep). This file records the exact, reproducible
commands for each v1.1 pass. Results, numbers and docs updates are a later stage.

Working directory is the repo root (`/home/shafin/projects/ledgerlens`). Do not commit
keys, env files, raw/dataset artifacts or models; do not push from this stage.

## What the eval script supports now

`scripts/eval.sh` keeps the existing modes (`--suite smoke|public|synthetic|all`,
`--llm` for local llama-server) and adds:

| Flag | Purpose |
|---|---|
| `--cloud-llm` | Hybrid pass on the pre-registered 180-doc sample against the cloud endpoint in `LL_LLM_*` env. Does **not** start local llama-server; runs `worker-llm` on host networking. |
| `--ocr-pass` | Deterministic pass (`LL_EXTRACTION_MODE=never`) with the doc `worker` on host networking so `glm_ocr`/`paddleocr_vl` engines can reach a HOST vision server. |
| `--corpus LIST` | Comma-separated subset filter: `cord,sroie,synth,confbench,synthetic` (`synth` = InvoiceOCR-Synth, `synthetic` = project generator). |
| `--scanned-only` | For the `synthetic` subset keep only non-digital, non-spreadsheet, non-expected-failure docs (the 45 scanned/degraded invoices in the full corpus; 30 in the hybrid sample). Public subsets are already scans and stay unchanged. |
| `--docs LIST` | Comma-separated document IDs to keep. |
| `--limit N` | Keep the first `N` selected documents (applied last). |
| `--label NAME` | Output/batch label (`A-Z a-z 0-9 . _ -`). |
| `--out PATH` | Raw JSON output path for `--cloud-llm`/`--ocr-pass` (default under `/var/tmp/opencode/p7-eval/<suite>-<stamp>/`). |
| `--dry-run` | Validate env/flags and print a redacted plan; starts nothing. |

Filters are applied in this order: base suite → `--hybrid-sample` (pre-registered 180-doc
sample) → `--corpus` → `--scanned-only` → `--docs` → `--limit`. Filter order matters: the
pre-registered sample is always selected first, so `--hybrid-sample --corpus sroie` is the
30 SROIE docs from the pre-registered sample, not an arbitrary 30. The raw JSON records
`hybrid_sample` and a `filters` object. An invalid filter or a filter selection that
matches 0 documents exits with code 2.

Env pass-through lives in the `&backend_env` anchor of `deploy/docker-compose.yml` (used by
the eval stack). All of these are forwarded with blank/default handling and are never
echoed by the scripts:

- `LL_LLM_API_STYLE` (default `chat_completions`; `responses` for Muse)
- `LL_LLM_EXTRA_HEADERS` (optional JSON object; invalid JSON fails the cloud preflight)
- `LL_LLM_SESSION_ID` (blank → provider-generated)
- `LL_OCR_ENGINE` (default `rapidocr`; or `glm_ocr` / `paddleocr_vl`)
- `LL_OCR_ENGINE_FALLBACK` (unset → `rapidocr`; explicitly blank disables per-page fallback;
  compose uses `${LL_OCR_ENGINE_FALLBACK-rapidocr}` so blank survives interpolation)
- `LL_OCR_VLM_BASE_URL`, `LL_OCR_VLM_MODEL`, `LL_OCR_VLM_API_KEY`

Preflight rules (fail fast, exit 2, names only — never values):

- `--cloud-llm` requires `LL_LLM_API_KEY`, `LL_LLM_BASE_URL`, `LL_LLM_MODEL`; validates
  `LL_LLM_API_STYLE` and `LL_LLM_EXTRA_HEADERS` (JSON object).
- `--ocr-pass` requires `LL_OCR_VLM_BASE_URL` and `LL_OCR_VLM_MODEL` when the primary or
  fallback engine is `glm_ocr`/`paddleocr_vl`; a non-loopback URL additionally requires
  `LL_OCR_VLM_API_KEY` (loopback = `127.0.0.1`, `localhost`, `[::1]`,
  `host.docker.internal`). Local rapidocr needs no remote config.

Networking / firewall note (P3 caveat): on this dev box the firewall blocks
container→host traffic from the compose bridge (verified in P3), so `scripts/eval.sh`
reuses the existing host-networking pattern rather than adding a second mechanism:

- `--cloud-llm` runs `worker-llm` with `network_mode: host` and DB/Redis at
  `127.0.0.1:5433` / `127.0.0.1:6380` (same override as the hybrid `worker-llm`).
- `--ocr-pass` runs the doc `worker` with the same `network_mode: host` +
  `127.0.0.1:5433` / `127.0.0.1:6380` override, so host vision servers on
  `127.0.0.1:8082/8083/11434` are reachable. Bind those servers on loopback and start
  them yourself; `eval.sh` never starts/installs model servers.

## Handling keys (never echo values)

Keep each pass's env file **outside the repo** under `/var/tmp/opencode/v11/` with mode
`600`. Never `cat`/`echo` it, never use `set -x`, never put keys in `deploy/.env` or in
committed files. Check presence only, e.g. `[ -n "${LL_LLM_API_KEY:-}" ] && echo key-set`.

```bash
mkdir -p /var/tmp/opencode/v11 && chmod 700 /var/tmp/opencode/v11
umask 077
# create /var/tmp/opencode/v11/<pass>.env with values (editor or install -m 600 /dev/stdin)
chmod 600 /var/tmp/opencode/v11/<pass>.env
```

Each command sources its env file with `set -a` / `set +a` and uses a distinct
`EVAL_LOG` and `--out` so passes never overwrite each other. The scripts only print
`set`/`unset` for keys and headers; tests assert sentinel secrets never appear in output.

Sanity-check a pass before spending anything (prints style/model/engine, only `set` for
key/base URL; starts no containers):

```bash
set -a; source /var/tmp/opencode/v11/deepseek.env; set +a
bash scripts/eval.sh --suite all --cloud-llm --dry-run
```

---

## Subsetting cheat sheet

| Desired docs | Suite/filter combination | Count |
|---|---|---:|
| Pre-registered hybrid sample | `--suite all --hybrid-sample` (automatic with `--cloud-llm`) | 180 |
| Pre-registered sample's SROIE docs | `--suite all --hybrid-sample --corpus sroie` | 30 |
| SROIE full | `--suite public --corpus sroie` (or `--suite all --corpus sroie`) | 100 |
| Synthetic scanned (full corpus) | `--suite synthetic --scanned-only` | 45 |
| SROIE 100 + synthetic scanned 45 | `--suite all --corpus sroie,synthetic --scanned-only` | 145 |
| Hybrid-sample SROIE 30 + synthetic scanned | `--suite all --hybrid-sample --corpus sroie,synthetic --scanned-only` | 60 |
| Exact IDs | add `--docs id1,id2,...` | — |

`--suite synthetic --scanned-only` yields 15 PDF + 15 JPG + 10 PNG + 5 TIFF scanned
invoices (the 45 core scanned/degraded docs; paired targets, digital PDFs, spreadsheets and
hostile/edge files excluded).

---

## Pass 1 — Cloud text LLM: DeepSeek V4.1 Flash (`chat_completions`)

Env file `/var/tmp/opencode/v11/deepseek.env` (replace placeholders with provider values;
never echo the file):

```dotenv
LL_LLM_BASE_URL=<provider OpenAI-compatible base URL, e.g. https://.../v1>
LL_LLM_MODEL=<DeepSeek V4.1 Flash model id>
LL_LLM_API_KEY=<secret key>
LL_LLM_API_STYLE=chat_completions
# Optional: LL_LLM_EXTRA_HEADERS={"X-...":"..."}
# Optional: LL_LLM_SESSION_ID=<stable session id>
```

Command (pre-registered 180-doc hybrid sample; no local llama-server started):

```bash
set -a; source /var/tmp/opencode/v11/deepseek.env; set +a
EVAL_LOG=/var/tmp/opencode/v11/cloud-deepseek.log \
bash scripts/eval.sh --suite all --cloud-llm \
  --label deepseek-v4.1-flash \
  --out /var/tmp/opencode/v11/cloud-deepseek-v4.1-flash-raw.json
```

Expected output line: `== EVAL V11 PASS OK kind=cloud label=deepseek-v4.1-flash (<out>)`.
This runs `eval.harness run --suite all --mode hybrid --hybrid-sample` against the cloud
endpoint (`LL_EXTRACTION_MODE=auto`, `LL_LLM_QUEUE_ENABLED=true`, `worker-llm` on host
networking). It writes raw JSON only and does **not** touch `eval-latest.json`,
`docs/EVALUATION.md` or charts.

## Pass 2 — Cloud text LLM: Muse Ember 1.1 (`responses` style)

Env file `/var/tmp/opencode/v11/muse.env`:

```dotenv
LL_LLM_BASE_URL=<provider base URL>
LL_LLM_MODEL=<Muse Ember 1.1 model id>
LL_LLM_API_KEY=<secret key>
LL_LLM_API_STYLE=responses
# Optional: LL_LLM_EXTRA_HEADERS={"X-...":"..."}
# Optional: LL_LLM_SESSION_ID=<stable session id>
```

Command:

```bash
set -a; source /var/tmp/opencode/v11/muse.env; set +a
EVAL_LOG=/var/tmp/opencode/v11/cloud-muse.log \
bash scripts/eval.sh --suite all --cloud-llm \
  --label muse-ember-1.1 \
  --out /var/tmp/opencode/v11/cloud-muse-ember-1.1-raw.json
```

`LL_LLM_API_STYLE=responses` makes `ai/llm.py` POST `/responses` with `instructions`,
`input`, and `text.format.json_schema`; the provider is preflighted to reject any other
style value before containers start.

## Pass 3 — Cloud vision probe on 30 SROIE docs — **NOT SUPPORTED as image-direct field extraction**

Status check (code as of this prep):

- `eval/harness` is API-driven: it uploads documents and scores the API's extraction
  record (`eval/harness/runner.py`). It has no image-direct mode.
- The API has no image→fields path. `LL_EXTRACTION_MODE` is `auto|always|never`
  (`apps/api/ledgerlens/config.py`); `OpenAICompatibleProvider.extract_json`
  (`apps/api/ledgerlens/ai/llm.py`) accepts only `system`/`user` **text** strings and sends
  text messages to `/chat/completions` or `/responses`.
- `glm_ocr` / `paddleocr_vl` (`apps/api/ledgerlens/ai/ocr_vlm.py`) are image-direct **OCR**
  (rendered page PNG → image_url → OCR text lines), not image→field extraction. They are
  exercised by the specialist OCR passes below.

Therefore there is **no supported image-direct cloud vision probe** to run right now.
Do not mislabel a text-LLM pass as a vision probe. (If a text-only SROIE diagnostic is
ever useful, `--suite all --hybrid-sample --corpus sroie --cloud-llm` runs 30 SROIE docs
through OCR→text→cloud LLM, but it is not image-direct.)

### Smallest extension to support it (spec only — not built)

A harness-local probe that bypasses the API pipeline, leaving production code untouched:

1. New `eval/harness/vision_probe.py` with a `python -m eval.harness vision-probe`
   subcommand (flags: `--suite/--hybrid-sample/--corpus/--docs/--scanned-only/--limit` as
   today, plus `--api-style chat_completions|responses`, `--out`; endpoint/model/key/headers
   read from the existing `LL_LLM_BASE_URL`, `LL_LLM_MODEL`, `LL_LLM_API_KEY`,
   `LL_LLM_EXTRA_HEADERS` env; preflight reuses `scripts/lib/v11_preflight.sh` semantics).
2. For each selected doc, render page 1 to JPEG/PNG at 150 DPI with PyMuPDF (already a
   dependency; image files are read directly) and send one multimodal request with the
   existing extraction system prompt plus the same JSON schema from
   `ledgerlens.ai.schema`; `chat_completions` uses `{"type":"image_url","image_url":{...}}`
   content, `responses` uses input content with an image part. Parse the JSON response
   with `parse_llm_json`; on failure record a structured failure rather than raising.
3. Score each response with the existing `evaluate_extraction(doc, data, findings=[])`
   and aggregate with `aggregate_results`; write a `ledgerlens-eval-raw/1`-shaped file
   (`mode: "vision_direct"`, `documents`, `results`, `failures`, `timing`) so the existing
   merge/report path can consume it.
4. Unit tests with mocked HTTP transports for both API styles (no network, no keys printed).
   Estimated size ~180 lines + tests. Alternative (larger, touches production code): add a
   vision extraction mode to `ai/llm.py`/pipeline — not recommended for a probe.

If "vision probe" only needs image-direct **OCR**, the supported path today is the
specialist OCR command against a cloud OpenAI-compatible `/v1` VLM endpoint (uses
`LL_OCR_VLM_*`, fails fast without `LL_OCR_VLM_API_KEY` for a non-loopback URL), e.g.:

```bash
set -a; source /var/tmp/opencode/v11/cloud-vision-ocr.env; set +a   # LL_OCR_ENGINE=paddleocr_vl or glm_ocr
EVAL_LOG=/var/tmp/opencode/v11/cloud-vision-ocr.log \
bash scripts/eval.sh --suite all --hybrid-sample --corpus sroie --ocr-pass \
  --label cloud-vision-ocr-sroie30 \
  --out /var/tmp/opencode/v11/cloud-vision-ocr-sroie30-raw.json
```

This is image→text→deterministic extraction, not image→fields.

## Pass 4 — Specialist OCR passes: `glm_ocr`, `paddleocr_vl`, `rapidocr` on SROIE + synthetic scanned

Engine selection is per worker via `LL_OCR_ENGINE` (+ `LL_OCR_VLM_*`); `LL_EXTRACTION_MODE`
is forced to `never` by `--ocr-pass`, so these passes measure OCR + deterministic
extraction only (no LLM calls). Start the host vision servers yourself and bind them on
`127.0.0.1:8082` (GLM OpenAI-compatible `/v1`), `127.0.0.1:8083` (PaddleOCR-VL
`/v1`), or `127.0.0.1:11434` (Ollama native `/api/chat`, no `/v1` suffix). `eval.sh` uses
host networking for the worker (P3 firewall caveat above), so `127.0.0.1` host ports are
reachable from the container.

### 4a. GLM-OCR

`/var/tmp/opencode/v11/glm-ocr.env`:

```dotenv
LL_OCR_ENGINE=glm_ocr
# explicitly blank = pure engine (no per-page rapidocr fallback); unset defaults to rapidocr
LL_OCR_ENGINE_FALLBACK=
LL_OCR_VLM_BASE_URL=http://127.0.0.1:8082/v1   # or http://127.0.0.1:11434 for Ollama /api/chat
LL_OCR_VLM_MODEL=<glm-ocr model id>
# LL_OCR_VLM_API_KEY= (only needed for a non-loopback URL)
```

```bash
set -a; source /var/tmp/opencode/v11/glm-ocr.env; set +a
EVAL_LOG=/var/tmp/opencode/v11/ocr-glm.log \
bash scripts/eval.sh --suite all --corpus sroie,synthetic --scanned-only --ocr-pass \
  --label glm-ocr-sroie100-synth45 \
  --out /var/tmp/opencode/v11/ocr-glm-sroie100-synth45-raw.json
```

### 4b. PaddleOCR-VL

`/var/tmp/opencode/v11/paddleocr-vl.env`:

```dotenv
LL_OCR_ENGINE=paddleocr_vl
LL_OCR_ENGINE_FALLBACK=
LL_OCR_VLM_BASE_URL=http://127.0.0.1:8083/v1
LL_OCR_VLM_MODEL=<paddleocr-vl model id>
```

```bash
set -a; source /var/tmp/opencode/v11/paddleocr-vl.env; set +a
EVAL_LOG=/var/tmp/opencode/v11/ocr-paddle.log \
bash scripts/eval.sh --suite all --corpus sroie,synthetic --scanned-only --ocr-pass \
  --label paddleocr-vl-sroie100-synth45 \
  --out /var/tmp/opencode/v11/ocr-paddle-sroie100-synth45-raw.json
```

### 4c. RapidOCR baseline

`/var/tmp/opencode/v11/rapidocr.env`:

```dotenv
LL_OCR_ENGINE=rapidocr
LL_OCR_ENGINE_FALLBACK=
```

```bash
set -a; source /var/tmp/opencode/v11/rapidocr.env; set +a
EVAL_LOG=/var/tmp/opencode/v11/ocr-rapidocr.log \
bash scripts/eval.sh --suite all --corpus sroie,synthetic --scanned-only --ocr-pass \
  --label rapidocr-sroie100-synth45 \
  --out /var/tmp/opencode/v11/ocr-rapidocr-sroie100-synth45-raw.json
```

Notes:

- Each command above runs the same 145 docs (SROIE 100 + synthetic scanned 45) for a
  like-for-like engine comparison. For per-subset raw files swap the selection:
  SROIE only `--suite public --corpus sroie`; synthetic scanned only
  `--suite synthetic --scanned-only`; hybrid-sample scanned only
  `--suite all --hybrid-sample --corpus synthetic --scanned-only` (30 docs).
- Blank `LL_OCR_ENGINE_FALLBACK=` gives pure-engine numbers. Set
  `LL_OCR_ENGINE_FALLBACK=rapidocr` to measure the production fallback chain instead.
- The raw JSON includes per-doc `provider`/`model` and evaluation fields. Engine
  metadata (`engine_requested`, `engine_used`, `fallback`, `fallback_reason`) is persisted
  by the pipeline in OCR quality metadata (`ai/ocr.py::_build_remote_result`) and can be
  inspected from document detail/history; it is not copied into the harness raw results.

---

## Prep validation commands (no network / no benchmarks)

```bash
cd apps/api
uv run python -m pytest tests/test_eval_harness.py tests/test_plan7_eval_fixes.py tests/test_eval_v11.py -q
uv run ruff check ../../eval/harness/corpus.py ../../eval/harness/__main__.py tests/test_eval_v11.py
cd ../..
bash -n scripts/eval.sh scripts/lib/v11_preflight.sh
```

`tests/test_eval_v11.py` covers the new corpus/scanned/ID filters and filter ordering after
`--hybrid-sample`, preflight key/header/URL validation (including that secret values never
appear in output), `eval.sh --dry-run` for cloud and OCR passes, conflicting flags, and the
compose env pass-through. No full suite, no benchmark runs, no model servers and no cloud
calls are performed by these tests.

## Holds

- Never commit `eval/data/`, `deploy/.env`, keys/env files, models or raw run artifacts.
- Never echo `LL_LLM_API_KEY`, `LL_OCR_VLM_API_KEY`, `LL_LLM_EXTRA_HEADERS`,
  `LL_LLM_SESSION_ID` or provider URLs on any command line or log.
- Do not modify `docs/EVALUATION.md`, `eval/reports/eval-latest.json` or README numbers in
  this prep stage; raw outputs under `/var/tmp/opencode/v11/` feed the later results stage.
