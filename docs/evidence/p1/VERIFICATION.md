# P1 verification evidence (walking skeleton)

- **Commit:** see `git log --oneline --grep="P1"` (initial P1 commit + review-fix commit)
- **Date:** 2026-12-22 · **Hardware:** 16 vCPU, 14 GB RAM, RTX 3050 Laptop (4 GB)

## DoD gate (three commands, all exit 0)

Command: `bash scripts/gates/task-gate.sh "bash scripts/clean_smoke.sh" "bash scripts/api_checks.sh" "cd apps/web && npm ci && npm run build"`

| Step | Command | Observed |
|---|---|---|
| 1 | `bash scripts/clean_smoke.sh` (compose `down -v` → `up --build --wait` → `smoke.sh` with `EXPECT_FRESH=1` → `down`) | clean volume; fresh doc id; corrupt PDF → `failed/UNREADABLE_PDF`; fixture processed in **0 s** (sub-second); extraction/evidence/duplicate/415 assertions pass; `SMOKE OK` + `CLEAN-SMOKE OK` |
| 2 | `bash scripts/api_checks.sh` (starts db+redis, runs checks, stops them) | ruff: All checks passed; mypy: Success, no issues in 19 files; pytest: **28 passed** |
| 3 | `cd apps/web && npm ci && npm run build` | `tsc --noEmit` clean; Vite build `✓ built in ~0.5 s` |

## Screenshot gate (observed by vision agent, not just captured)

| Artifact | What was observed |
|---|---|
| `/var/tmp/opencode/shots/p1-walking-skeleton.png` | Uploaded invoice selected; status "completed"; fields incl. INV-2026-0042, ACME SUPPLIES LTD, $1,320.00; line items "Widget A" ($100 × 10 = $1,000) & "Widget B"; no layout defects — **PASS** |
| `/var/tmp/opencode/shots/p1-findings.png` | "incomplete_slip.pdf" selected with amber "needs review" badge; Validation findings panel lists 4 MISSING_REQUIRED_FIELD entries; legible — **PASS** |

Repro: clean stack up → `cd apps/web && node scripts/screenshot-p1.mjs` (writes both PNGs).

## Review panel (P1)

- Round 1: R1 BLOCKED, R2 CHANGES_REQUESTED, Q1 APPROVE, Q2 CHANGES_REQUESTED → fixes applied.
- Round 2 (re-review + fresh confirmation): results recorded in `state/handoff/latest.md`.

## Scope checks

- Holds: repo has **no remote** (`git remote -v` empty — nothing pushed); session folder untouched;
  no datasets/models/secrets committed (`.gitignore` covers `.env`, `models/`, `eval/data/`, blobs).
- Brief-relevant tests: 28 backend tests cover text extraction, deterministic extraction (incl.
  label-anchoring / no invented values), validators, API contract, dedupe, atomics, errors.
