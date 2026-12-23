# Session handoff — 2026-12-24 (P7 evaluation corpus, harness, reports & benchmarks)

## Objective (this session)
Execute Plan 7 on the existing LedgerLens repo: public-dataset adapters, deterministic synthetic
suite (150 invoices / 10 layouts / anomalies / degraded scans / paired PDF↔XLSX / injection /
hostile), API-driven eval harness and metrics, search MRR/nDCG evaluation, repeated benchmarks +
200-doc batch + preprocess ablation, real measured reports/charts, gates and review panel.

## Phase / plan
- Phase: **P7 — DONE** · Plan: `docs/plans/07-evaluation-benchmarks.md` (approved `20ccc98`, closed)
- Spec: §12–13, §14/§17 deliverables, ADR-0005, NORTH-STAR metrics
- Deadline 2026-12-27 · Repo `/home/shafin/projects/ledgerlens`, branch `main`, no remote.
- Next plan: `docs/plans/08-delivery.md` (P8 delivery).

## Decisions made (append-only; full list in `state/session-state.json`)
- Reused existing 375 public files + GT (no re-download; raw stays gitignored `eval/data/`);
  canonical adapters exclude absent GT fields; InvoiceOCR-Synth's JPEG-under-`.png` files upload
  with sniffed `.jpg` (API magic check preserved).
- Synthetic generator/spec/query set committed; generated 185-file corpus stays gitignored. Every
  scanned page gets a unique subtle 9×8 tint pattern (0 accidental perceptual near-duplicates).
- Full deterministic pass over 375 public + 185 synthetic docs; hybrid pass on pre-registered
  180-doc sample (120 public = 30/corpus; ConfBench 10 originals ×3; 60 synthetic = 30 digital +
  30 scanned incl. all injection docs). Clean FPR measured only on synthetic non-pair docs;
  hallucination only explicit-null synthetic GT.
- Report drift guard `--check-report`; charts rendered by Pillow PNG; observer reviewed and
  passed after label/zero-bar/corpus-name fixes.
- Evaluation exposed and fixed: Celery daemonic OCR children can't spawn OCR pool (fallback
  watchdog), real LLM queue wait needs `allow_join_result()`, instruction-like untrusted lines
  redacted before prompting/evidence mapping, tabular label synonyms, mixed-type line-item sort.
- Modernized `bench.sh`/`bench_api.py`/`bench_ingest.py`/`render_benchmarks.py`: 3×1000-page
  API runs (median/range), 3 warm OCR repeats, 200-doc mixed batch, peak RSS; benchmark docs
  regenerated/verified.
- Never committed datasets, secrets or models; no remote/push; compose stack down.

## Risks / open questions
- Public extraction accuracy remains low (CORD/SROIE/InvoiceOCR-Synth/ConfBench) due to GT
  schema/layout differences (e.g. ConfBench `GrossTotal`/`Advertiser` vs `NetAmountDue`/agency);
  reported honestly with concrete examples. Hybrid clean-doc FPR 2/23 from OCR noise.
- Search rerank improves nDCG +0.07 but CPU p95 ~1.41 s (default off; no-rerank search p95 <90 ms).
- Injection redaction is heuristic line filtering, not a formal guarantee; hybrid sample is 180
  docs; evaluation scores record 0 only; preprocess ablation n=30 synthetic scans.
- Pending founder confirmations: north-star draft, repo name `ibraramin/ledgerlens`, walkthrough
  recording method, optional hosted backend. `docs/NORTH-STAR.md` "Current stage" is still stale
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
| Final Plan 7 gate | `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/eval.sh --suite smoke" "bash scripts/bench.sh" "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md"` → `/var/tmp/opencode/gates/gate-20261224-045455.log` | **PASS 4/4** (`GATE PASSED (4 command(s))`) |
| Backend checks | gate step 1 | ruff `All checks passed!`; mypy `Success: no issues found in 68 source files`; pytest **311 passed** (44.89 s) incl. eval + P7 regression tests |
| Eval smoke | gate step 2 | `EVAL SMOKE OK` (`/var/tmp/opencode/p7-eval/smoke-20261224-045551/smoke-report.json`) |
| Full evaluation | `bash scripts/eval.sh --suite all --llm` deterministic pass + hybrid v2 rerun (logs `/var/tmp/opencode/p7-eval-all.log`, `/var/tmp/opencode/p7-eval-hybrid-v2.log`); raw `/var/tmp/opencode/p7-eval/all-20261224-020420/{deterministic-raw,hybrid-raw-v2}.json`; report `eval/reports/eval-latest.json` | deterministic **555 completed, 0 unexpected failures, 5 expected hostile rejections**; hybrid **180 completed, 0 failures** (126 hybrid + 54 deterministic-only); report commit `83d548e` |
| Extraction / validation / hallucination stats | `eval/reports/eval-latest.json`; `docs/EVALUATION.md` | synthetic deterministic 0.999 exact / 99.4% table; hybrid 0.998 / 96.7%; validation 48/48 det + 14/14 hybrid; FPR 1/72 det + 2/23 hybrid; hallucination 0/52 + 0/17; injection 0/5 leaks; reconciliation 30 pairs P/R/F1/acc 1.0; ablation exact 0.679→0.797 |
| Search evaluation | `eval/search_eval_synth.json` (36 queries) + report | keyword MRR 0.9398 / nDCG 0.9503; semantic 0.7806 / 0.7086; hybrid 0.8715 / 0.8042; hybrid+rerank 0.9167 / 0.8747 |
| Benchmarks | `bash scripts/bench.sh` → `eval/reports/perf-20261224-045711.json` → `docs/BENCHMARKS.md` (gate step 3) | `BENCH OK`; 1000-page API median **2.86 s** (2.63–2.87, 3); OCR warm **2.12 p/s** (2.086–2.129); 200-doc batch **200/200 in 6.94 s**; docs p95 47.89 ms; upload ack 17.04 ms; peak RSS 636 MB |
| Preprocess ablation | `cd apps/api && uv run python ../../scripts/preprocess_ablation.py` → `eval/reports/preprocess-ablation.json` | 30 scanned docs: on 99.57% scalar / 96.67% table exact / 0.749 s/doc; off 100% scalar / 33.33% table exact / 0.697 s/doc |
| Charts visual review | `docs/evidence/p7/SCREENSHOT-REVIEW.md`; observer round 1 FAIL → fixes → round 2/3 **PASS** | 4 PNGs `docs/assets/eval/*.png` legible, zero bars marked, corpus labels expanded |
| Review panel | `docs/evidence/p7/VERIFICATION.md` → Review panel | (pending final panel message) |
| Holds honored | `git ls-files` / `.gitignore` / `git status`; compose down; llama stopped | no `eval/data`, `deploy/.env`, models or secrets tracked; no remote added; one plan only |

## Screenshots / artifacts
- `docs/assets/eval/{field_f1,accuracy_by_subset,validation_reliability,search_quality}.png` —
  observer PASS (legible labels above bars; zero markers visible; corpus names distinct).
- `eval/reports/eval-latest.json` + `eval/reports/eval-20261224-020420/{report.json,summary.md}` —
  committed measured report (also commits `eval/reports/preprocess-ablation.json`).
- `eval/reports/perf-20261224-045711.json` + `docs/BENCHMARKS.md` — final bench artifact verified.
- Evidence docs: `docs/EVALUATION.md`, `docs/TESTING.md`, `docs/SECURITY.md`,
  `docs/evidence/p7/{VERIFICATION,SCREENSHOT-REVIEW}.md`.

## Next session signposts
- Branch/tip: `main@27eba75` (code tip `83d548e`; panel-close commit follows after review)
- State: `state/session-state.json` (phase `P7-complete`; decisions/open_risks/next_actions/artifacts appended)
- Handoff: `state/handoff/latest.md` · Context: `docs/activeContext.md`
- Plan: `docs/plans/07-evaluation-benchmarks.md` (DONE) · Next: `docs/plans/08-delivery.md`
- First action: fresh session → P8 delivery; read state/handoff/activeContext/NORTH-STAR/plan 08;
  alignment check; present P8 refinement at Approve gate (blast radius/revert/DoD); ask founder
  confirmations before any GitHub push.
- Holds: no GitHub push before P8; never commit datasets/secrets/models; one plan per session;
  compose stack down; llama-server stopped; no config/model changes mid-session.
