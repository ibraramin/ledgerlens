# Active Context (rolling memory)

## Current task
**P8 delivery COMPLETE (2026-12-24).** Public repo https://github.com/ibraramin/ledgerlens · Pages
https://ibraramin.github.io/ledgerlens/ · release/tag `v1.0.0` at `8ecba20` (walkthrough MP4,
7,011,618 B, sha256 `ef19ea0a…`). Final local gate **PASS 6/6** at `8ecba20`
(`/var/tmp/opencode/gates/gate-20261224-111443.log`): 315 backend tests (53.16 s), 326 web tests /
26 files, Playwright live 10 + demo 1, delivery_check `--local` 89 checks, eval + benchmark drift
checks. Hosted CI green: `51515936620` @`8ecba20`, `51517056930` @`2193262` (backend 313 passed +
2 fastembed skips; web green). Pages `51513736048` success @`21ea4ac`; deployed demo E2E passed +
observer PASS; `delivery_check --live` **PASS (102 checks)** at `8ecba20` and `2193262`. Panels:
round 1 R1 CHANGES_REQUESTED (fixed `8ecba20`), R2/Q1/Q2 APPROVE; post-fix re-review R1/R2/R3
APPROVE, Q3 CHANGES_REQUESTED → fixed `3283aa4` → Q3 re-review APPROVE. Post-close CI
`51518072104` green @`3283aa4`; `delivery_check --live` PASS (102 checks) @`3283aa4`. No
blockers; submission delivered.

## Project
- Repo: `/home/shafin/projects/ledgerlens` · branch `main` · remote `origin`
  (`https://github.com/ibraramin/ledgerlens.git`, public) · deadline **2026-12-27**
- North star: `docs/NORTH-STAR.md` (confirmed; Plans 1–8 complete) · Spec:
  `docs/specs/001-ledgerlens.md` · Plans `00`–`08` (all DONE) · ADRs `0001`–`0005`
- Docs: `README.md`, `docs/{ARCHITECTURE,SCHEMA,PIPELINES,PROMPTS,AI_DISCLOSURE,WALKTHROUGH,
  DELIVERABLES,EVALUATION,BENCHMARKS,TESTING,SECURITY}.md`; diagrams in `docs/assets/`
- Evidence: `docs/evidence/p8/{VERIFICATION,SCREENSHOT-REVIEW}.md`; `docs/evidence/p1..p7/`
- Release: https://github.com/ibraramin/ledgerlens/releases/tag/v1.0.0

## P8 delivery at a glance
- **Docs/diagrams:** README rewrite; architecture + pipeline + ER diagrams; data dictionary +
  index rationale; pipelines, prompts, AI disclosure, walkthrough, deliverables docs; MIT
  `LICENSE`; committed screenshots + walkthrough poster; observer PASS (local + deployed).
- **CI/Pages:** `.github/workflows/ci.yml` (ParadeDB PG19 + Redis services, ruff/mypy/pytest,
  eval/bench drift, delivery check; web typecheck/Vitest/builds) + `pages.yml` (static
  `VITE_DEMO=true` → GitHub Pages). `PW_DEPLOYED_URL` + `./`-relative demo navigations for the
  `/ledgerlens/` subpath.
- **Walkthrough:** 9 chapters, 3:46, 1440×900 H.264/AAC + TTS narration, recorded on the real
  compose stack (`scripts/walkthrough.sh`, `scripts/walkthrough_video.py`,
  `apps/web/scripts/walkthrough.mjs`); release asset `walkthrough.mp4`.
- **CI-caught fixes:** `.gitignore` `data/` had excluded `apps/web/src/data/*` → `/data/`
  root-only + 4 files + ignored-source guard; two probe tests moved to `tmp_path`; evidence/CHANGELOG
  committed. Full history in `docs/evidence/p8/VERIFICATION.md`.
- **Panel fixes (`8ecba20`):** README env templates; AI disclosure compose-profile claim;
  PIPELINES backoff; ARCHITECTURE repo map; delivery_check hardening (`.env.*`, missing-run fail,
  tag ancestry, no MP4 body read); walkthrough partial-start teardown. Release/tag re-cut at
  `8ecba20` (asset unchanged). Close commit (docs/state only) records final CI, verdicts and
  updates state/handoff/context/NORTH-STAR stage/README repo map/CHANGELOG.

## In progress
- None — delivery complete; close commit pushed after this file.

## Next (in order)
1. Nothing required for submission. Optional follow-ups only: pin Actions by commit SHA, clean
   supporting screenshots, human-narrated walkthrough, branch protection on `main`. Hosted backend
   stays out of scope (ADR-0004).

## Blockers / holds
- None blocking. Holds: never commit datasets/secrets/models (`eval/data`, `deploy/.env`, models
  gitignored); static Pages demo only; no force-push; compose stack down; llama-server stopped.
- P8 residuals (non-blocking): mutable major action tags + Node 20 deprecation warnings; live
  checks status-level (tag ancestry + latest CI on HEAD + latest Pages success; Pages run is
  @`21ea4ac`); no branch protection/custom domain; walkthrough has transient loading/filter
  frames (observer PASS); supporting screenshot polish notes; synthesized narration; P7 and
  earlier residuals remain in `state/session-state.json`.
