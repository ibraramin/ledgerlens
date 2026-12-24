# Plan 8 Verification — delivery: docs, CI, Pages demo, walkthrough, release

Status: **PASS** (2026-12-24) · Plan: `docs/plans/08-delivery.md` · Delivery code/docs tip at the
final local gate: `8ecba20` (tag `v1.0.0` re-cut there after round-1 panel fixes). Commits after
the gated tip are docs/evidence/state only (CI green run `51517056930` on `2193262`).

## Commands run

| Step | Command | Artifact / result |
|---|---|---|
| Initial local gate (pre-panel, at `a4d1d1c`) | `PW_SHOTS_DIR=/var/tmp/opencode/shots/p8 bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh" "PW_SHOTS_DIR=/var/tmp/opencode/shots/p8 bash scripts/e2e.sh" "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md" "python3 scripts/render_benchmarks.py --report eval/reports/perf-20261224-051746.json --doc docs/BENCHMARKS.md --check"` | **PASS 5/5** — log `/var/tmp/opencode/gates/gate-20261224-104806.log` (later CI-fix commits moved HEAD; superseded by the final gate below) |
| Final local gate (at `8ecba20`) | `PW_SHOTS_DIR=/var/tmp/opencode/shots/p8 bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh" "PW_SHOTS_DIR=/var/tmp/opencode/shots/p8 bash scripts/e2e.sh" "WALKTHROUGH_VIDEO=/var/tmp/opencode/p8-walkthrough/walkthrough.mp4 bash scripts/delivery_check.sh --local" "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md" "python3 scripts/render_benchmarks.py --report eval/reports/perf-20261224-051746.json --doc docs/BENCHMARKS.md --check"` | **PASS 6/6** — log `/var/tmp/opencode/gates/gate-20261224-111443.log` |
| Backend checks | gate step 1 (`scripts/api_checks.sh`) | ruff `All checks passed!`; mypy `Success: no issues found in 68 source files`; pytest **315 passed** in 53.16 s |
| CI backend (hosted runner) | GitHub Actions `ci.yml` run `51515936620` on `8ecba20` | ruff/mypy clean; **313 passed, 2 skipped** (fastembed model cache absent on the runner — the two model-dependent tests skip by design); eval/benchmark drift checks and delivery check PASS |
| Web checks | gate step 2 (`scripts/web_checks.sh`) | `tsc --noEmit` clean; Vitest **326 passed / 26 files**; live + demo builds OK |
| CI web (hosted runner) | run `51515936620` | typecheck, Vitest, `npm run build`, `npm run build:demo` PASS |
| CI (close-evidence commit) | GitHub Actions `ci.yml` run `51517056930` on `2193262` | **success** — backend (313 passed + 2 fastembed skips; eval/bench drift + delivery checks) and web jobs green · https://github.com/ibraramin/ledgerlens/actions/runs/51517056930 |
| Playwright E2E | gate step 3 (`scripts/e2e.sh`) | live journey **10 passed (22.8 s)**; demo journey **1 passed**; 24 screenshots in `/var/tmp/opencode/shots/p8/`; logs `/var/tmp/opencode/p6-e2e-live.log`, `/var/tmp/opencode/p6-e2e-demo.log` |
| Evaluation drift guard | gate step 5 | `EVAL CHECK OK: docs/EVALUATION.md results block matches eval/reports/eval-latest.json` |
| Benchmark drift guard | gate step 6 | `verified docs/BENCHMARKS.md matches the report` (perf-20261224-051746.json) |
| Walkthrough recording | `bash scripts/walkthrough.sh` | log `/var/tmp/opencode/p8-walkthrough.log`; `/var/tmp/opencode/p8-walkthrough/walkthrough.mp4` (226.44 s, 7,011,618 B, **sha256 `ef19ea0adba4f9852f64d9ec82ab9f3403af7b878089be6361cd42f20d2a68f1`**; h264 1440×900 25 fps + aac 22.05 kHz mono), poster `docs/assets/walkthrough-poster.jpg` (158,149 B, t = 74.1 s); chapter timings `/var/tmp/opencode/p8-walkthrough/timings.json`; audio level `ffmpeg -af volumedetect` → mean −22.0 dB, max −1.7 dB (`/var/tmp/opencode/p8-walkthrough/volumedetect.log`) |
| Walkthrough encode check | `WALKTHROUGH_VIDEO=…/walkthrough.mp4 bash scripts/delivery_check.sh --local` | 89 delivery checks OK incl. video/audio stream, size and duration (60–900 s) |
| Public repo + CI + Pages | `gh repo create ibraramin/ledgerlens --public`; `git push -u origin main`; Pages enabled with `build_type=workflow` | public repo live; **CI `51515936620` success on `8ecba20`** (https://github.com/ibraramin/ledgerlens/actions/runs/51515936620); Pages `51513736048` success on `21ea4ac` (https://github.com/ibraramin/ledgerlens/actions/runs/51513736048) |
| Deployed demo E2E | `cd apps/web && PW_MODE=demo PW_DEPLOYED_URL=https://ibraramin.github.io/ledgerlens/ PW_SHOTS_DIR=/var/tmp/opencode/shots/p8-deployed npx playwright test e2e/demo.spec.ts` | **1 passed (21.5 s; test body 21.1 s)**; 7 screenshots captured against the live Pages URL; observer addendum PASS |
| Local Pages subpath pre-flight | `dist-demo` served under `/ledgerlens/` (127.0.0.1:8901), same Playwright command | **1 passed (14.5 s)**; screenshots `/var/tmp/opencode/shots/p8-prefix/` (7) |
| Release + tag | annotated `v1.0.0` at `8ecba20`; `gh release create v1.0.0 … walkthrough.mp4` | release https://github.com/ibraramin/ledgerlens/releases/tag/v1.0.0; asset `walkthrough.mp4` 7,011,618 B — downloaded asset sha256 equals local above; tag object `a60b49e8…` → commit `8ecba20` |
| Live delivery checks | `bash scripts/delivery_check.sh --live` (at `8ecba20` and again at `2193262`) | **DELIVERY CHECK OK (102 checks passed)**: public repo/homepage, Pages HTTP 200 + root + snapshot (10 docs), latest CI green on HEAD, latest Pages run green, release published + asset 200, remote tag + tag on main history, `origin/main` == HEAD, clean tree |

## Claim → evidence

| Claim | Evidence | Observed |
|---|---|---|
| Docs complete and internally consistent | `README.md`, `docs/{ARCHITECTURE,SCHEMA,PIPELINES,PROMPTS,AI_DISCLOSURE,WALKTHROUGH,DELIVERABLES,TESTING}.md`, `LICENSE`, diagrams + screenshots | 9 deliverables + 7 brief tasks mapped in `docs/DELIVERABLES.md`; README links resolve; `delivery_check --local` checks docs/links/hygiene/workflow YAML; round-1 panel doc issues fixed in `8ecba20` (env docs, compose-profile claim, backoff formula, repo map) |
| Diagrams readable | `docs/assets/architecture.{dot,svg,png}`, `architecture-pipeline.{dot,svg,png}`, `schema.{dot,svg,png}`; `SCREENSHOT-REVIEW.md` | Graphviz sources committed; rendered by `dot`; all 14 tables/FKs in ER diagram; observer PASS (non-blocking: schema column detail small at inline width) |
| Walkthrough recorded on the real stack | `scripts/walkthrough.sh` + `apps/web/scripts/walkthrough.mjs` + `scripts/walkthrough_video.py`; `/var/tmp/opencode/p8-walkthrough/walkthrough.mp4` | 9 chapters, 226.4 s, 6.69 MB, h264/aac, audio present; poster re-cut to settled detail frame (74.1 s); observer PASS (local + deployed); release asset live and sha256-matches local |
| CI green | `.github/workflows/ci.yml`; run `51515936620` on `8ecba20` | backend + web jobs **success** (see command table; earlier run failures/fixes below) |
| Pages demo live and functional | `.github/workflows/pages.yml`; `curl` checks; deployed Playwright; observer addendum | index 200, snapshot 200 (776,170 B, 10 docs); Pages run `51513736048` success; deployed E2E **1 passed (21.5 s)**; 7 screenshots PASS |
| Delivery checks work | `scripts/delivery_check.sh --local` / `--live` | local **89 checks OK**; live **102 checks OK** at `8ecba20` (includes tag-ancestry, missing-run failure, env-variant hygiene, ignored-source guard) |
| Release v1.0.0 | GitHub Release `v1.0.0`; `git ls-remote --tags origin 'refs/tags/v1.0.0*'` | release published, asset `walkthrough.mp4` 200; tag peeled commit `8ecba20`; tag re-cut after panel fixes (initial tag `0323e76`/`c7b8f48` deleted and recreated; asset unchanged) |
| Holds honored | `git ls-files`, history scan, `.gitignore`, `delivery_check` | no `eval/data`, `deploy/.env`, `.gguf`/`.onnx`, models or secrets tracked; raw data/models gitignored; initial history audit (52 commits, largest blob 1.37 MB, only `.env.example` paths) clean; no force-push; tag moved by delete/recreate only |
| Review panel | below | round 1: R1 CHANGES_REQUESTED (fixed `8ecba20`), R2/Q1/Q2 APPROVE; post-fix re-review verdicts recorded below in the close commit |

## CI-caught delivery defects and fixes (no product behaviour change)

1. **`21ea4ac` — ignored web source.** `.gitignore`'s broad `data/` rule silently excluded
   `apps/web/src/data/{DataContext.tsx,liveApi.ts,liveApi.test.ts,mode.ts}`; the pushed repo lacked
   a web module and the first Pages build (`51513592458` on `a4d1d1c`) plus the CI web job failed
   with missing-module TypeScript errors. Fixed: ignore is root-only `/data/`, the 4 files are
   tracked, and `scripts/delivery_check.py` now fails if any code/doc file is present locally but
   ignored/untracked.
2. **`59b5fa9` — host-only test paths.** CI run `51513736050` on `21ea4ac` failed in
   `test_corrupt_pdf_bytes_raise_unreadable` and
   `test_sheet_without_invoice_layout_yields_empty_envelope_not_invented` because they read
   hardcoded `/var/tmp/opencode/p2probe-*` files that existed only on the build host. Converted to
   pytest `tmp_path`; 315 tests pass locally, 313 pass + 2 legitimate fastembed skips on CI.
3. **Evidence not yet committed.** CI run `51514404568` on `59b5fa9` passed tests but correctly
   failed `delivery_check --local` because `CHANGELOG.md` and `docs/evidence/p8/*` were still
   untracked; committed in `0323e76` → CI run `51514940098` **success** (first green run).

## Live delivery (2026-12-24)

- **Repo:** https://github.com/ibraramin/ledgerlens — public, description/homepage/topics set
  (homepage `https://ibraramin.github.io/ledgerlens/`), MIT `LICENSE`, no remote existed pre-P8.
- **Commit chain:** `5ec2800` docs/diagrams/license/north-star → `5485501` CI/Pages/delivery checks
  → `a4d1d1c` walkthrough recorder/poster → `21ea4ac` ignored-source fix + guard → `59b5fa9`
  portable probe tests → `0323e76` evidence/CHANGELOG → `8ecba20` round-1 panel fixes.
- **Workflow runs:** Pages `51513736048` success@`21ea4ac`; CI `51515936620` success@`8ecba20`.
  History of failures and fixes is in the table above (transparent, not hidden). Post-fix CI
  `51517056930` is green on close-evidence commit `2193262`.
- **Demo:** https://ibraramin.github.io/ledgerlens/ — index HTTP 200, `demo/snapshot.json` 200
  (776,170 B, 10 documents); deployed-demo Playwright passed and screenshots were observer-reviewed
  (`docs/evidence/p8/SCREENSHOT-REVIEW.md`, `/var/tmp/opencode/shots/p8-deployed/`). Pages build is
  static `VITE_DEMO=true` only (founder decision: no hosted backend).
- **Walkthrough:** release asset `walkthrough.mp4` 7,011,618 B (sha256 `ef19ea0a…` matches local),
  poster committed, chapter guide `docs/WALKTHROUGH.md`. Recorded from the real compose stack with
  hybrid extraction and fastembed (`ledgerlens-walkthrough` project, torn down afterwards).
- **Release/tag:** `v1.0.0` recreated at `8ecba20` after round-1 panel fixes; the initial release
  (tag `0323e76`) was deleted and re-cut with the same asset. `delivery_check --live` PASS
  (102 checks) at `8ecba20` and at `2193262`.

## Review panel — round 1 and post-fix re-review

Round 1 (dispatched in parallel on `0323e76` + live Pages/release):

| Lane | Agent / session | Verdict | Key findings |
|---|---|---|---|
| R1 technical accuracy | reviewer `ses_d5989d74affeh13d5E4oIRLz6T` | **CHANGES_REQUESTED** | (1) `docs/AI_DISCLOSURE.md` claimed an "optional compose profile" for llama.cpp that compose does not define; (2) live `state/session-state.json`, `state/handoff/latest.md`, `docs/activeContext.md` were still P7-stale and `VERIFICATION.md` pointed at the handoff; (3) `README.md` mis-described the two env templates. Non-blocking: build-window dates, PIPELINES backoff formula, ARCHITECTURE repo map (`ocr` under `ai/`). |
| R2 CI/security/hygiene | reviewer `ses_d5989d744ffepji38xtd3F4T4t` | **APPROVE** | No blockers. Notes: Actions on mutable major tags (trusted main-only builds); live checks were existence-level (tag target, missing runs); `.env.*` variants/untracked plain files; walkthrough teardown on partial `up`; MP4 status check loaded whole body; Node 20 deprecation annotation is note-only. |
| Q1 verbatim scope | requirements-reviewer `ses_d5989d743ffem14sxVlUVgreOc` | **APPROVE** | All 9 deliverables + Tasks 1–7 + technology alternatives mapped; founder decisions/holds honored; CI-fix commits are delivery necessities (restored missing web source, portable tests); limitations candid. |
| Q2 acceptance/evidence | requirements-reviewer `ses_d5989d742ffek4Z5Xk38PvyC0U` | **APPROVE** | Independently re-verified at `0323e76`: delivery checks 89/101, CI/Pages run history matches evidence, Pages/snapshot bytes match, ffprobe + local/release sha256 match, observer PASS. Non-blocking close-evidence updates: gate log was pre-fix (rerun at close HEAD), fill placeholders/state/handoff, cite audio-log artifact, rerun `--live` after close commit. |

**Round-1 fixes committed in `8ecba20`:**
- `docs/AI_DISCLOSURE.md`: removed the non-existent compose profile; host-native `llama-server` via
  `scripts/start_llm.sh` is the only wired path; build window corrected to 2026-12-22..24 (deadline
  2026-12-27).
- `README.md`: configuration section now explains `deploy/.env.example` (compose/auth/optional
  overrides; DB/Redis URLs built in compose) vs root `.env.example` (app-local defaults) accurately.
- `docs/PIPELINES.md`: backoff documented as `0.25 s × (attempt + 1)` (matches `ai/llm.py`).
- `docs/ARCHITECTURE.md`: repo map lists `ocr` under `ai/`, not `pipeline/`.
- `scripts/delivery_check.py`: `.env.*` variants detected (`.env.example` allowed); missing CI/Pages
  runs fail instead of skipping; release-asset HTTP check no longer reads the 7 MB body; tag target
  must be an ancestor of HEAD; ignored-source guard added earlier is retained.
- `scripts/walkthrough.sh`: marks the stack started before `up` so the EXIT trap cleans up partial
  failures.
- Final local gate **PASS 6/6** at `8ecba20` (`gate-20261224-111443.log`); CI `51515936620` green;
  tag/release re-cut at `8ecba20`; `delivery_check --live` **PASS (102 checks)**.
**Post-fix re-review (dispatched on `2193262` + live release/Pages):**

| Lane | Agent / session | Verdict | Notes |
|---|---|---|---|
| R1 technical accuracy (re-review) | reviewer `ses_d597ce80dffe05gSYZcG5gHC4w` | **APPROVE** | All 3 round-1 blockers verified fixed (compose-profile claim removed, state/handoff/context current, env docs accurate) + nits fixed; no new blocking inaccuracy. Nitpicks: deployed-E2E duration 21.1 vs 21.5 s (clarified here as 21.5 s total / 21.1 s body); README deploy-template wording (clarified that extraction/LLM are compose-substituted); CHANGELOG shorthand (clarified CI-on-HEAD vs latest Pages). |
| R2 CI/security/hygiene (re-review) | reviewer `ses_d597ce806ffeUFugYZWT9bOqBY` | **APPROVE** | Verified `.env.*` regex, missing-run failure, MP4 no-body check, tag ancestry, partial-start teardown; no new blockers. Notes tracked: remote-vs-local tag SHA equality, `LLM_STARTED` partial start (local tool), ignored-source guard scope message, mutable action tags. |
| R3 fresh confirmation | reviewer `ses_d597ce805ffeQmE19HiLsQNsvy` | **APPROVE** | Independently confirmed live CI `51517056930` @`2193262`, Pages/fetch, release asset sha256, tag→`8ecba20`, gate log 6/6, round-1 fixes and hygiene. Nitpick: README repo map `p1..p7` (fixed in close commit). |
| Q3 fresh requirements confirmation | requirements-reviewer `ses_d597ce804ffe4hVw67xqYLsdbD` | **CHANGES_REQUESTED** → fixed `3283aa4` → **APPROVE** (re-review `ses_d59770025ffegQdvyILNSYH9XR`) | Deliverables 1–9, Tasks 1–7, founder decisions all pass. Blocking: the final-CI run (`51517056930` @`2193262`) was not yet cited in evidence/state/handoff and phase/next actions still said re-review/close pending. Non-blocking: repo map `p1..p8`, NORTH-STAR stage "in progress", deployed-E2E duration 21.1 vs 21.5. Re-review verified the citations, `phase: P8-complete`, next-actions, README/NORTH-STAR/CHANGELOG/duration fixes; no blockers. |

**Close-commit updates (docs/evidence/state only):** recorded CI `51517056930` @`2193262` and the
post-fix verdicts above in `VERIFICATION.md`, `state/handoff/latest.md`, `state/session-state.json`
(`phase: P8-complete`) and `docs/activeContext.md`; README repo map → `evidence/p1..p8/` and
config wording clarified; `NORTH-STAR.md` current stage → Plans 1–8 complete (founder-authorized
stage edit); CHANGELOG wording; deployed-E2E duration disambiguated (21.5 s total, 21.1 s test).
No application/test/workflow files changed after the gated tip `8ecba20` other than documentation.

**Post-close verification (after `3283aa4` push):** CI run `51518072104` **success**
@`3283aa4` (backend + web; https://github.com/ibraramin/ledgerlens/actions/runs/51518072104);
`scripts/delivery_check.sh --live` **PASS (102 checks)** @`3283aa4`; Q3 re-review **APPROVE**.
All later commits are docs/state only.
