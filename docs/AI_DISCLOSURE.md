# AI-Assisted Development Disclosure — LedgerLens

Owner: orchestrator · Audience: reviewers of this repository · Last verified: 2026-12-24

This document states plainly where AI was used in building LedgerLens, what runs as AI inside the
product, what was human-verified and how, and what remains uncertain. It is written to be checked
against the repository: every claim below points to a file, artifact, or test.

## 1. Scope of AI assistance

LedgerLens was built from **2026-12-22 to 2026-12-24** for a 5-day, deadline-driven portfolio
build (submission deadline 2026-12-27) for an AI Engineer job application; see `docs/NORTH-STAR.md`
and `docs/plans/00-master-roadmap.md`.
AI assistance was used extensively across the whole build:

- **Planning and design:** drafting the north-star, specification (`docs/specs/001-ledgerlens.md`),
  architecture decision records (`docs/adr/0001`–`0005`), and the phase plans
  (`docs/plans/01`–`08`).
- **Implementation:** backend (FastAPI, Celery, extraction/validation/search pipelines, Alembic
  migrations, tests), frontend (Vite/React/TypeScript SPA, Playwright E2E), evaluation harness and
  synthetic corpus generator, deployment (Docker Compose, nginx), and scripts.
- **Evaluation and documentation:** benchmark/eval harness, metrics, charts, `docs/EVALUATION.md`,
  `docs/BENCHMARKS.md`, `docs/SECURITY.md`, `docs/TESTING.md`, this disclosure, and `docs/PROMPTS.md`.
- **Adversarial review:** AI review agents were used as independent reviewers for correctness,
  security, contracts, and requirement coverage (see §2).

**Human-owned decisions.** The brief (`docs/brief/Ai Engineer Task 1.3.pdf`), the goal,
constraints, and north-star direction came from the founder. The founder approved each plan at an
approval gate before implementation, made go/no-go decisions between phases, chose the
walkthrough capture/narration method (scripted capture of the real local stack plus synthesized
narration — see `docs/WALKTHROUGH.md`), and confirmed the north-star draft
(`docs/NORTH-STAR.md`). Final responsibility for what is
submitted, and for every claim in the docs, is human-owned.

**What this means for a reviewer.** Code and documentation were AI-drafted under human direction
and reviewed with the process below. They are not hand-written artifacts; treat the repository's
code, tests, committed reports, and evidence files as the source of truth rather than the prose of
any single document.

## 2. How AI was used in development

Development ran as agentic coding sessions through the **opencode harness**, with separate roles
for planning/orchestration, implementation, and independent review. Multiple model families were
used across implementation and review; the committed repository does **not** record the specific
model names/versions of the coding agents, so none are claimed here.

The working rules of record (session lifecycle, file-based state, evidence gates) were enforced by
the build harness and are summarized by the artifacts they produced:

- **Plan-first, one plan per session.** Each phase (`01`–`08`) was written and approved before code;
  `state/session-state.json` keeps an append-only decision log, and `state/handoff/latest.md` is
  regenerated at the end of every session.
- **Evidence gates, not prose.** Every plan's Definition of Done is a runnable command run through
  `scripts/gates/task-gate.sh` (e.g. `scripts/api_checks.sh`, `scripts/web_checks.sh`,
  `scripts/e2e.sh`, `scripts/bench.sh`, `scripts/eval.sh --suite smoke`,
  `scripts/alembic_check.sh`). Completion claims in handoffs pair a claim with the command run and
  its observed result. A non-zero exit means the task was not done.
- **Screenshot gate.** After every visual/UI change, screenshots were captured and actually
  inspected (recorded in `docs/evidence/p*/SCREENSHOT-REVIEW.md`), not assumed from a green build.
- **Research-first gate for presentation/content changes** (e.g. `docs/evidence/p5/RESEARCH.md`
  before UI copy).
- **Parallel review panel after every major phase.** At least two code-reviewer lanes plus at least
  two requirements-reviewer lanes reviewed each phase in parallel with disjoint scopes; blocking
  findings had to cite evidence (`file:line`, test, or artifact) and be resolved, then re-reviewed.
  The verdicts are recorded in each `docs/evidence/p*/VERIFICATION.md` (for example the P7 panel:
  R1/R2/R3 + Q1/Q2/Q3, all final APPROVE, zero unresolved blockers).
- **North-star alignment checks.** Each session restated the goal and checked the active plan
  against `docs/NORTH-STAR.md` before executing.

These process rules lived in the build harness configuration, which is not part of this repository;
what is committed is the resulting state log, plans, evidence files, and handoff records.

**AI output was never accepted on assertion.** The verification gates that had to pass before work
was considered done included, at P7 close:

- backend: `ruff`, `mypy`, **315 pytest tests**;
- web: `tsc`, **326 Vitest tests** (at P6 close), production + demo builds, Playwright live and demo
  E2E journeys;
- evaluation: `eval.sh --suite smoke` in the gate, full 555-document deterministic +
  180-document hybrid evaluation committed as a report (`eval/reports/eval-latest.json`, report
  commit `004dc20`), plus a docs drift guard
  (`python -m eval.harness --check-report … --doc docs/EVALUATION.md`) that fails if
  `docs/EVALUATION.md` diverges from the committed report;
- benchmarks: `scripts/bench.sh` regenerating `eval/reports/perf-*.json` and
  `docs/BENCHMARKS.md` (checked against the artifacts);
- migrations: `alembic upgrade head` + `alembic check`.

## 3. Runtime AI in the product

At runtime LedgerLens uses **local, open-weight models** with deterministic code around them. No
model was trained or fine-tuned for this project.

| Role | Model / component | How it runs |
|---|---|---|
| Invoice/receipt extraction (Tier B, optional tier) | **Qwen3-4B-Instruct-2507 Q4_K_M** GGUF (`unsloth/Qwen3-4B-Instruct-2507-GGUF`) | Served by **llama.cpp** `llama-server` (OpenAI-compatible `/v1/chat/completions`, `response_format: json_schema`, `--jinja`, single slot); host-native CUDA by default via `scripts/start_llm.sh` (no compose service/profile is defined for it — `docs/ARCHITECTURE.md`) |
| Embeddings (search) | **embeddinggemma-300m** (`google/embeddinggemma-300m`, 768-d) | fastembed ONNX; hash-based fallback exists when models are absent |
| Reranker (optional search rerank, top 25) | **bge-reranker-base** (`BAAI/bge-reranker-base`) | fastembed cross-encoder; lexical fallback exists |
| OCR | **RapidOCR** with bundled **PP-OCRv6 small ONNX** models (default) | onnxruntime CPU, no system dependencies |
| OCR (optional, v1.1) | **GLM-OCR** or **PaddleOCR-VL** (operator-supplied vision model) | Selected via `LL_OCR_ENGINE=glm_ocr|paddleocr_vl` against an operator-configured OpenAI-compatible `/v1` or Ollama endpoint (`LL_OCR_VLM_*`); not used by default; per-page fallback to RapidOCR (`LL_OCR_ENGINE_FALLBACK`, default `rapidocr`) |

Key properties:

- **Deterministic tier always runs and always produces a result.** The LLM tier is optional: it runs
  only when `LL_EXTRACTION_MODE` and the auto policy call for it (`pipeline/fuse.py:should_run_llm`),
  and any LLM failure falls back to the deterministic envelope with an `llm_fallback:<error>`
  warning. The product works with no LLM at all.
- **No cloud API keys required.** The default configuration points at `http://127.0.0.1:8081/v1`
  and the default compose stack is local-only (`127.0.0.1`). An optional cloud adapter slot exists as
  a provider interface but is never required and is not configured by default. Data stays on the
  machine by default.
- **Selectable provider and OCR engines (v1.1, ADR-0006) are opt-in.** The same
  `OpenAICompatibleProvider` can target any OpenAI-compatible endpoint/model through env
  (`LL_LLM_BASE_URL`, `LL_LLM_MODEL`, `LL_LLM_API_KEY`, `LL_LLM_API_STYLE` = `chat_completions` or
  `responses`, optional `LL_LLM_EXTRA_HEADERS`/`LL_LLM_SESSION_ID`); the production default remains
  local Qwen3-4B via llama.cpp. OCR engines `glm_ocr` and `paddleocr_vl` are optional additions next
  to the default `rapidocr`, with per-page fallback to RapidOCR. When a remote engine/LLM is
  configured, document text or rendered page images are sent to that endpoint — the operator opts in.
  During v1.1 evaluation only, cloud **text-LLM** and cloud **vision-probe** calls were made against
  public (SROIE) and project-synthetic documents; no private documents were sent and no cloud calls
  occur in the default offline configuration. Evaluation results and limits are in
  `docs/EVALUATION.md` (v1.1 section).
- **Weights are not in git.** `scripts/setup_models.sh` downloads models once into
  `~/models/ledgerlens` (gitignored) with SHA-256 verification for the pinned llama.cpp `b13604`
  release tarballs and the Qwen GGUF (SHA-256
  `3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597`); ADR-0002 records the
  choices and fallbacks. `docs/evidence/p3/VERIFICATION.md` records the observed download/probe.
- **No chat, RAG, or query-planner model calls exist.** The only production prompt is the versioned
  extraction prompt documented in `docs/PROMPTS.md` (verified by grepping the runtime tree).

## 4. Human-verified vs AI-generated, and how it was checked

- **AI-generated:** application code, tests, scripts, migrations, diagrams/charts, and most
  documentation prose were drafted by AI coding agents within the plans.
- **Human-directed and reviewed:** the founder set the brief, goal, non-goals, and north-star;
  approved each phase plan; made go/no-go calls; and reviewed the delivered results. Every phase
  additionally passed an independent AI review panel and a runnable gate, and UI phases passed a
  visual screenshot review.
- **Committed evidence per phase:** `docs/evidence/p1/VERIFICATION.md` through `p7/VERIFICATION.md`
  record commands run, claim→evidence tables, observed results, model/benchmark outputs, and panel
  verdicts; visual phases add `SCREENSHOT-REVIEW.md`. `state/handoff/latest.md` and
  `state/session-state.json` hold the running decisions and risks. Gate logs and screenshots were
  written to `/var/tmp/opencode/` on the build machine and are referenced by path in the evidence
  files rather than committed.
- **Evaluation integrity:** `docs/EVALUATION.md` is rendered from `eval/reports/eval-latest.json`
  (pinned to commit `004dc20`) and guarded by the `--check-report` drift check; the eval harness,
  synthetic generator, metrics, and tests are committed so numbers can be reproduced
  (`docs/TESTING.md` lists the commands).
- **Explicitly recorded exception:** Plan 7 declared only evaluation files, but running the
  evaluation exposed real production defects (OCR process-pool failure under daemonic Celery
  children, LLM queue wait, prompt-injection line redaction, tabular label gaps, a sort-key crash).
  They were fixed under P7 with a written **scope waiver** recorded in
  `docs/evidence/p7/VERIFICATION.md`, `CHANGELOG.md`, `docs/EVALUATION.md`, and
  `state/session-state.json` — not hidden.
- **Residuals are not suppressed:** non-blocking findings and known weaknesses are kept in
  `state/session-state.json` (`open_risks`), `docs/EVALUATION.md` (Limitations), and
  `docs/SECURITY.md` (Residual risks).

## 5. Honest limitations and residual risks of the AI components

These are measured/observed limitations, not hypotheticals:

- **Public-dataset extraction accuracy is low.** On the public corpora (CORD-v2, SROIE,
  InvoiceOCR-Synth, Amazon ConfBench) field accuracy is far below the synthetic suite: ground-truth
  schemas and layouts differ from the canonical invoice rules (e.g. CORD receipts have no
  supplier/date/currency GT and print cash/change amounts; ConfBench labels `total` as
  `GrossTotal` and customer as `Advertiser`). The synthetic suite scores 0.999 deterministic /
  0.998 hybrid exact accuracy, but it is generated from 10 project-owned templates, so that number
  is **optimistic relative to real-world scans**. Shared-sample ablation: hybrid lifts macro exact
  accuracy 0.679 → 0.797 and table exact-match 65.6% → 71.1% over deterministic; full-five-field
  line-item table exact is 63.9% deterministic / 71.1% hybrid. See `docs/EVALUATION.md`.
- **Hybrid clean-document false positives: 2/23 (8.7%).** Both come from OCR noise on the synthetic
  suite (`synth-074`, `synth-078`); deterministic FPR is 1/72 (1.4%).
- **Prompt-injection defense is heuristic.** The redaction filter is line-based regex; paraphrased
  or reformatted instructions rely on the untrusted-data fence, the strict output schema, and the
  evidence gate. The evaluation observed 0 leaks across 5 adversarial documents in both modes, and
  0 invented values on explicit-null GT slots (0/52 deterministic, 0/17 hybrid) — that is evidence
  for those documents, not a general security proof.
- **Rerank latency.** Adding bge-reranker-base improves nDCG@10 (~+0.08) but costs ~1.39 s p95 on
  CPU, so rerank is off by default and search stays under ~85–131 ms p95 without it.
- **Evaluation scope limits.** The hybrid pass covers a pre-registered 180-document sample
  (126 live-Qwen hybrid + 54 deterministic-only); the full deterministic pass covers 555 valid
  documents + 5 expected hostile rejections. Only record 0 of multi-record documents is scored.
  Public GT field coverage is partial and excluded where absent. The OCR-preprocessing ablation is
  n=30 synthetic scans.
- **The 4B model is the weakest assumption.** Qwen3-4B Q4 on 4 GB VRAM is the accuracy/latency
  ceiling for the local LLM tier (ADR-0002); the deterministic-first fusion and evidence gate are
  the mitigations, and the measured numbers above are what they deliver today.
- **Not a compliance-certified system.** LedgerLens is a portfolio-grade local application, not a
  certified accounting, tax, or audit system; it has no SOC 2/ISO 27001-style certification, no
  multi-tenant isolation (single workspace: any authenticated user sees all documents), no TLS
  termination in the default local compose stack, and no guarantee of accounting correctness.
  Extracted values are review aids and should be checked by a person.
- Full residual list: `state/session-state.json` → `open_risks`.

## 6. Dataset, model, and software attribution and licensing

**Evaluation datasets (evaluation only; raw files never redistributed).** Raw public data is
downloaded into the gitignored `eval/data/` directory and is not committed; `eval/manifest.json`
records source, split, license, selection, and checksums, and `eval/datasets/README.md` documents
the builder.

| Corpus | Source | License | Handling |
|---|---|---|---|
| CORD-v2 (`cord`) | HF `naver-clova-ix/cord-v2`, test split | CC-BY-4.0 | 100 files; not redistributed |
| SROIE (`sroie`) | HF `jsdnrs/ICDAR2019-SROIE`, test split | CC-BY-4.0 | 100 files; not redistributed |
| InvoiceOCR-Synth (`synth`) | HF `alamgirqazi/invoice-ocr-synthetic`, train split | CC-BY-4.0 | 100 files; not redistributed |
| Amazon ConfBench (`confbench`) | HF `amazon/ConfBench`, test split | **CC-BY-NC-4.0** (evaluation-only) | 75 files (25 originals + 2 degradation variants); not redistributed |
| Synthetic suite | `eval/synth/generate.py` (project-owned, seed 42) | project-owned | Generator/spec/query set committed; generated corpus gitignored |

DocILE was skipped because its access is token-gated (ADR-0005). No dataset was used for training.

**Models and components.** Sources and pins are recorded in `scripts/setup_models.sh`, ADR-0002,
and `docs/EVALUATION.md`; the repository does **not** reproduce the upstream license texts, so use
each project's own license/model card:

- Qwen3-4B-Instruct-2507 Q4_K_M GGUF — `unsloth/Qwen3-4B-Instruct-2507-GGUF` (see upstream model
  card and base-model license; not asserted in this repository).
- embeddinggemma-300m — `google/embeddinggemma-300m` (see upstream model card).
- bge-reranker-base — `BAAI/bge-reranker-base` (see upstream model card).
- RapidOCR + PP-OCRv6 small ONNX models — see the RapidOCR and PaddleOCR upstream licenses.
- GLM-OCR — MIT-licensed model weights (see upstream model card; optional, operator-supplied).
- PaddleOCR-VL — Apache-2.0 (see upstream model card; the tested artifact was the 1.6 GGUF run
  via llama.cpp; optional, operator-supplied).
- llama.cpp (release `b13604`) — see the llama.cpp project license.
- PostgreSQL via ParadeDB image (pg_search + pgvector), Redis, FastAPI, Celery, SQLAlchemy,
  React/Vite, and other dependencies — see their respective licenses and lockfiles.

The repository's own source code is released under the **MIT License** (`LICENSE`); that license does
not relicense the third-party datasets, models, or dependencies listed above.

## 7. Where to verify

- `docs/PROMPTS.md` — complete runtime prompt text, composition, injection defenses, versioning.
- `docs/EVALUATION.md` and `eval/reports/eval-latest.json` — measured results, method, datasets,
  limitations.
- `docs/SECURITY.md` — security model and prompt-injection summary.
- `docs/TESTING.md` — every test/gate command.
- `docs/evidence/p1`–`p7` — per-phase commands, observed results, screenshots, panel verdicts.
- `state/session-state.json` and `state/handoff/latest.md` — decision log, open risks, next actions.
- `CHANGELOG.md` — milestone record.
