# Session handoff — 2026-12-24 (P7 evaluation corpus, harness, reports & benchmarks)

## Objective (this session)
Execute Plan 7 on the existing LedgerLens repo: public-dataset adapters, deterministic synthetic
suite (150 invoices / 10 layouts / anomalies / degraded scans incl. TIFF / paired PDF↔XLSX /
injection / hostile), API-driven eval harness and metrics, search MRR/nDCG evaluation, repeated
benchmarks + 200-doc batch + preprocess ablation, real measured reports/charts, gates, parallel
review panel and fixes.

## Phase / plan
- Phase: **P7 — DONE** · Plan: `docs/plans/07-evaluation-benchmarks.md` (approved `20ccc98`, closed)
- Spec: §12–13, §14/§17 deliverables, ADR-0005, NORTH-STAR metrics
- Deadline 2026-12-27 · Repo `/home/shafin/projects/ledgerlens`, branch `main`, no remote.
- Next plan: `docs/plans/08-delivery.md` (P8 delivery).

## Decisions made (append-only; full list in `state/session-state.json`)
- Reused existing 375 public files + GT (no re-download; raw stays gitignored `eval/data/`);
  canonical adapters exclude absent GT fields; InvoiceOCR-Synth JPEG-under-`.png` files upload
  with sniffed `.jpg` (API magic check preserved).
- Synthetic generator/spec/query set committed; generated 185-file corpus stays gitignored.
  45 scanned docs = 15 PDF + 15 JPG + 10 PNG + 5 TIFF; every page gets a unique subtle 9×8 tint
  pattern (0 accidental perceptual near-duplicates); 30 pairs (6 perturbed), 5 injection docs,
  5 hostile/edge files.
- Full deterministic pass over 375 public + 185 synthetic docs; hybrid pass on pre-registered
  180-doc sample (120 public = 30/corpus; ConfBench 10 originals ×3; 60 synthetic = 30 digital +
  30 scanned incl. all injection docs).
- Validation detection counts each synthetic core anomaly once, including paired sources, excluding
  partner targets (64/64 det, 27/27 hybrid); clean FPR excludes all paired docs (1/72, 2/23);
  hallucination only explicit-null synthetic GT (0/52, 0/17).
- Table-exact compares only GT-present line-item fields (bipartite matching), ignores predicted
  fields absent from GT, and is uniformly reported only on full five-field line-item GT corpora
  (InvoiceOCR-Synth + synthetic); partial-GT CORD/ConfBench remains in field-level F1 only.
- Report drift guard `--check-report`; Pillow PNG charts; observer PASS after label/zero-bar/
  corpus-name/FPR-label fixes.
- Evaluation exposed and fixed: Celery daemonic OCR children can't spawn OCR pool (watchdog
  fallback), real LLM queue wait requires `allow_join_result()`, instruction-like untrusted lines
  redacted before prompting/evidence mapping (direct + split lines), tabular label synonyms,
  mixed-type line-item sort key; scope waiver for these production defects recorded in evidence.
- CLI hardening from review: non-zero exit on unexpected failures, token via `LL_EVAL_TOKEN` env,
  seed threaded into report, relative query path, cleanup flags set pre-start.
- Never committed datasets, secrets or models; no remote/push; compose stack down; llama stopped.

## Risks / open questions
- Public extraction accuracy remains low (CORD/SROIE/InvoiceOCR-Synth/ConfBench) due to GT
  schema/layout differences (e.g. ConfBench `GrossTotal`/`Advertiser` vs `NetAmountDue`/agency);
  reported honestly with concrete examples. Hybrid clean-doc FPR 2/23 from OCR noise.
- Search rerank improves nDCG ~+0.08 but CPU p95 ~1.39 s (default off; no-rerank search p95 <83 ms).
- Injection redaction is line-heuristic (paraphrases rely on fencing/evidence gate); hybrid sample
  180 docs; evaluation scores record 0 only; preprocess ablation n=30 synthetic scans; benchmark
  OCR/batch spreads vary with host load (documented across runs).
- Pending founder confirmations: north-star draft, repo name `ibraramin/ledgerlens`, walkthrough
  recording method, optional hosted backend. `docs/NORTH-STAR.md` "Current stage" is stale
  (founder-owned; flagged, not edited).
- Earlier P4/P5/P6 residuals remain recorded in `state/session-state.json`.

## Blockers
- None.

## Next actions (ordered)
1. Fresh session → **P8 delivery** (`docs/plans/08-delivery.md`): README, architecture/DB schema
   docs, AI disclosure/prompts, walkthrough script + recording, public GitHub repo
   `ibraramin/ledgerlens` + Pages demo, CI workflow, final panels and submission checklist.
2. Ask founder the pending confirmations (north-star draft, repo name/visibility, walkthrough
   method, optional hosted backend) before any push.

## Uncommitted files
- none (close commit at tip).

## Verification table (claim → evidence)
| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| Final Plan 7 gate | `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/eval.sh --suite smoke" "bash scripts/bench.sh" "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md"` → `/var/tmp/opencode/gates/gate-20261224-051608.log` | **PASS 4/4** (`GATE PASSED (4 command(s))`) |
| Backend checks | gate step 1 | ruff `All checks passed!`; mypy `Success: no issues found in 68 source files`; pytest **315 passed** (46.80 s) |
| Eval smoke | gate step 2 | `EVAL SMOKE OK` (`/var/tmp/opencode/p7-eval/smoke-20261224-051709/smoke-report.json`) |
| Full evaluation | deterministic combined raw `…/deterministic-raw-v3.json` (public + synthetic rerun with TIFF/GT fixes) + hybrid `…/hybrid-raw-v2.json` (rerun after injection redaction); merge → `eval/reports/eval-latest.json` + `eval/reports/eval-20261224-020420/report.json` (`git_commit 004dc20`) | deterministic **555 completed, 0 unexpected failures, 5 expected hostile rejections**; hybrid **180 completed, 0 failures** (126 hybrid + 54 deterministic-only); logs `/var/tmp/opencode/p7-eval-all.log`, `/var/tmp/opencode/p7-eval-hybrid-v2.log` |
| Extraction / validation / hallucination stats | `eval/reports/eval-latest.json`; `docs/EVALUATION.md` | synthetic deterministic 0.999 exact / 99.4% table; hybrid 0.998 / 96.7%; validation **64/64** det (FPR 1/72) + **27/27** hybrid (FPR 2/23); hallucination 0/52 + 0/17; injection 0/5 both; reconciliation 30 pairs P/R/F1/acc 1.0; full-five-field table exact 63.9% det / 71.1% hybrid; ablation exact 0.679→0.797 and table exact 65.6%→71.1% |
| Search evaluation | `eval/search_eval_synth.json` (36 queries, 185 docs) + report | keyword 0.9350/0.9189; semantic 0.7806/0.7086; hybrid 0.8840/0.7989; hybrid+rerank 0.9167/0.8774 (MRR / nDCG@10) |
| Benchmarks | gate step 3; `eval/reports/perf-20261224-051746.json` → `docs/BENCHMARKS.md` | `BENCH OK`; 1000-page API median **3.12 s** (2.91–3.14, 3); OCR warm **2.137 p/s** (2.114–2.148); 200-doc batch **200/200 in 15.62 s** (12.8 docs/s); docs p95 44.88 ms; upload ack 15.84 ms; peak RSS 634.5 MB |
| Preprocess ablation | `cd apps/api && uv run python ../../scripts/preprocess_ablation.py` → `eval/reports/preprocess-ablation.json` | 30 seeded-random scans (10 JPG/9 PDF/6 PNG/5 TIFF): on 99.57% scalar / 96.67% table / 0.661 s/doc; off 100% / 23.33% / 0.604 s/doc |
| Charts visual review | `docs/evidence/p7/SCREENSHOT-REVIEW.md`; observer round 1 FAIL → fixes → final **PASS** | 4 PNGs `docs/assets/eval/*.png` legible; zero bars marked; corpus/reliability labels expanded |
| Review panel | `docs/evidence/p7/VERIFICATION.md` → Review panel | R1 **APPROVE** (round 1 CHANGES → fixed); R2 **APPROVED**; R3 fresh **APPROVE**; Q1 **APPROVE** (round 1 CHANGES → fixed); Q2 **APPROVE**; Q3 fresh **APPROVE**; zero unresolved blockers |
| Holds honored | `git ls-files` / `.gitignore` / `git status`; compose down; llama stopped | no `eval/data`, `deploy/.env`, models or secrets tracked; no remote added; one plan only |

## Screenshots / artifacts
- `docs/assets/eval/{field_f1,accuracy_by_subset,validation_reliability,search_quality}.png` —
  observer final PASS.
- `eval/reports/eval-latest.json` + `eval/reports/eval-20261224-020420/{report.json,summary.md}` —
  committed measured report (`git_commit 004dc20`); `eval/reports/preprocess-ablation.json` (30
  docs with IDs/formats).
- `eval/reports/perf-20261224-051746.json` + `docs/BENCHMARKS.md` — final bench artifact verified.
- Evidence docs: `docs/EVALUATION.md`, `docs/TESTING.md`, `docs/SECURITY.md`,
  `docs/evidence/p7/{VERIFICATION,SCREENSHOT-REVIEW}.md`.

## Next session signposts
- Branch/tip: `main@<close commit>` (code tip `004dc20`; prior docs `32260e4`)
- State: `state/session-state.json` (phase `P7-complete`; decisions/open_risks/next_actions/artifacts appended)
- Handoff: `state/handoff/latest.md` · Context: `docs/activeContext.md`
- Plan: `docs/plans/07-evaluation-benchmarks.md` (DONE) · Next: `docs/plans/08-delivery.md`
- First action: fresh session → P8 delivery; read state/handoff/activeContext/NORTH-STAR/plan 08;
  alignment check; present P8 refinement at Approve gate (blast radius/revert/DoD); ask founder
  confirmations before any GitHub push.
- Holds: no GitHub push before P8; never commit datasets/secrets/models; one plan per session;
  compose stack down; llama-server stopped; no config/model changes mid-session.
