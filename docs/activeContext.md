# Active Context (rolling memory)

## Current task
**P8 delivery LIVE (2026-12-24).** Public repo https://github.com/ibraramin/ledgerlens · Pages demo
https://ibraramin.github.io/ledgerlens/ · release/tag `v1.0.0` at `8ecba20` (walkthrough MP4 asset
7,011,618 B, sha256 `ef19ea0a…`). Final local gate **PASS 6/6** at `8ecba20`
(`/var/tmp/opencode/gates/gate-20261224-111443.log`): 315 backend tests (53.16 s), 326 web tests /
26 files, Playwright live 10 + demo 1, delivery_check `--local` 89 checks, eval + benchmark drift
checks. Hosted CI `51515936620` **green** @`8ecba20` (backend 313 passed + 2 fastembed skips;
web green); Pages `51513736048` success @`21ea4ac`; deployed demo E2E 1 passed (21.5 s) + observer
PASS; `scripts/delivery_check.sh --live` **PASS (102 checks)** @`8ecba20`. Round-1 panel: R1
CHANGES_REQUESTED (3 blocking doc/state issues fixed in `8ecba20`), R2/Q1/Q2 APPROVED; post-fix
re-review dispatched; close commit next.

## Project
- Repo: `/home/shafin/projects/ledgerlens` · branch `main` · remote `origin`
  (`https://github.com/ibraramin/ledgerlens.git`, public) · deadline **2026-12-27**
- North star: `docs/NORTH-STAR.md` (confirmed 2026-12-24; stage updated to Plans 1–7 complete + P8)
- Spec: `docs/specs/001-ledgerlens.md` · Plans: `00`–`08` (all done) · ADRs `0001`–`0005`
- Docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/SCHEMA.md`, `docs/PIPELINES.md`,
  `docs/PROMPTS.md`, `docs/AI_DISCLOSURE.md`, `docs/WALKTHROUGH.md`, `docs/DELIVERABLES.md`,
  `docs/EVALUATION.md`, `docs/BENCHMARKS.md`, `docs/TESTING.md`, `docs/SECURITY.md`
- Evidence: `docs/evidence/p8/{VERIFICATION,SCREENSHOT-REVIEW}.md`; earlier `docs/evidence/p1..p7/`

## P8 delivery at a glance
- **Docs/diagrams:** README rewrite; architecture + pipeline + ER diagrams
  (`docs/assets/{architecture,architecture-pipeline,schema}.{dot,svg,png}`); data dictionary +
  index rationale; pipeline + prompt + AI-disclosure + walkthrough + deliverables docs; MIT
  `LICENSE`; 10 committed screenshots; walkthrough poster; observer PASS (local + deployed).
- **CI/Pages:** `.github/workflows/ci.yml` (ParadeDB PG19 + Redis services, ruff/mypy/pytest,
  eval/bench drift, delivery check; web typecheck/Vitest/builds) + `pages.yml` (static
  `VITE_DEMO=true` build → Pages). `PW_DEPLOYED_URL` in Playwright config + `./`-relative demo
  navigations make the deployed demo E2E work on the `/ledgerlens/` subpath.
- **Walkthrough:** 9 chapters, 3:46, 1440×900 H.264/AAC + TTS narration, recorded from the real
  compose stack (`scripts/walkthrough.sh`, `scripts/walkthrough_video.py`,
  `apps/web/scripts/walkthrough.mjs`); release asset `walkthrough.mp4`.
- **CI-caught fixes:** `.gitignore` `data/` had excluded `apps/web/src/data/*` → `/data/`
  root-only + 4 files + ignored-source guard; two probe tests used host `/var/tmp` files →
  `tmp_path`; evidence/CHANGELOG committed. Full run history in `docs/evidence/p8/VERIFICATION.md`.
- **Round-1 panel fixes (`8ecba20`):** README env templates; AI disclosure compose-profile claim;
  PIPELINES backoff; ARCHITECTURE repo map; delivery_check hardening (`.env.*`, missing-run fail,
  tag ancestry, no MP4 body read); walkthrough partial-start teardown. Release/tag `v1.0.0` re-cut
  at `8ecba20` (asset unchanged).

## In progress
- Post-fix re-review lanes; close commit (panel verdicts, evidence/state/handoff finalization,
  final push + live check).

## Next (in order)
1. Record post-fix re-review verdicts; final close commit; push; wait CI green on close HEAD; rerun
   `bash scripts/delivery_check.sh --live`.
2. Optional follow-ups only: pin Actions by SHA, clean supporting screenshots, human-narrated
   walkthrough, branch protection. Hosted backend stays out of scope (ADR-0004).

## Blockers / holds
- None blocking. Holds: never commit datasets/secrets/models (`eval/data`, `deploy/.env`, models
  gitignored); static Pages demo only; no force-push; compose stack down; llama-server stopped.
- P8 residuals (non-blocking): mutable major action tags + Node 20 deprecation warnings; live
  checks status-level; Pages run is @21ea4ac (docs/scripts/tests-only commits after); no branch
  protection/custom domain; walkthrough has transient loading/filter frames (observer PASS);
  supporting screenshot polish notes; synthesized narration; P7 and earlier residuals remain in
  `state/session-state.json`.
