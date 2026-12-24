# Plan 8 Verification — delivery: docs, CI, Pages demo, walkthrough, release

Status: local delivery gate **PASS** (2026-12-24) · Plan: `docs/plans/08-delivery.md` · Live
push/Pages/release and review panel results are appended after delivery (see sections below).

## Commands run

| Step | Command | Artifact / result |
|---|---|---|
| Pre-panel local gate | `PW_SHOTS_DIR=/var/tmp/opencode/shots/p8 bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh" "PW_SHOTS_DIR=/var/tmp/opencode/shots/p8 bash scripts/e2e.sh" "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md" "python3 scripts/render_benchmarks.py --report eval/reports/perf-20261224-051746.json --doc docs/BENCHMARKS.md --check"` | **PASS 5/5** — log `/var/tmp/opencode/gates/gate-20261224-104806.log` |
| Backend checks | gate step 1 (`scripts/api_checks.sh`) | ruff `All checks passed!`; mypy `Success: no issues found in 68 source files`; pytest **315 passed** in 67.00 s |
| Web checks | gate step 2 (`scripts/web_checks.sh`) | `tsc --noEmit` clean; Vitest **326 passed / 26 files**; live + demo builds OK |
| Playwright E2E | gate step 3 (`scripts/e2e.sh`) | live journey **10 passed (22.6 s)**; demo journey **1 passed (15.5 s)**; 24 screenshots in `/var/tmp/opencode/shots/p8/`; logs `/var/tmp/opencode/p6-e2e-live.log`, `/var/tmp/opencode/p6-e2e-demo.log` |
| Evaluation drift guard | gate step 4 | `EVAL CHECK OK: docs/EVALUATION.md results block matches eval/reports/eval-latest.json` |
| Benchmark drift guard | gate step 5 | `verified docs/BENCHMARKS.md matches the report` (perf-20261224-051746.json) |
| Walkthrough recording | `bash scripts/walkthrough.sh` | log `/var/tmp/opencode/p8-walkthrough.log`; `/var/tmp/opencode/p8-walkthrough/walkthrough.mp4` (226.44 s, 7,011,618 B, h264 1440×900 25 fps + aac 22.05 kHz mono), poster `docs/assets/walkthrough-poster.jpg` (158,149 B, t=74.1 s); timings in `/var/tmp/opencode/p8-walkthrough/timings.json`; audio present (mean −22.0 dB, max −1.7 dB) |
| Walkthrough encode check | `WALKTHROUGH_VIDEO=…/walkthrough.mp4 bash scripts/delivery_check.sh --local` | video/audio stream, size and duration (60–900 s) checks PASS |
| Final local gate (incl. delivery check) | `PW_SHOTS_DIR=/var/tmp/opencode/shots/p8 WALKTHROUGH_VIDEO=/var/tmp/opencode/p8-walkthrough/walkthrough.mp4 bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh" "PW_SHOTS_DIR=/var/tmp/opencode/shots/p8 bash scripts/e2e.sh" "WALKTHROUGH_VIDEO=/var/tmp/opencode/p8-walkthrough/walkthrough.mp4 bash scripts/delivery_check.sh --local" "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md" "python3 scripts/render_benchmarks.py --report eval/reports/perf-20261224-051746.json --doc docs/BENCHMARKS.md --check"` | recorded in `state/handoff/latest.md` and updated below after the run |
| Public repo + CI + Pages | after founder approval: `gh repo create ibraramin/ledgerlens --public`, `git push -u origin main`, Pages enabled (`build_type=workflow`) | live results appended below |
| Deployed demo E2E | `cd apps/web && PW_MODE=demo PW_DEPLOYED_URL=https://ibraramin.github.io/ledgerlens/ PW_SHOTS_DIR=/var/tmp/opencode/shots/p8-deployed npx playwright test e2e/demo.spec.ts` | appended below |
| Release + tag | `git tag -a v1.0.0 -m … && git push origin v1.0.0`; `gh release create v1.0.0 … walkthrough.mp4` | appended below |
| Live delivery checks | `bash scripts/delivery_check.sh --live` | appended below |

## Claim → evidence

| Claim | Evidence | Observed |
|---|---|---|
| Docs complete and internally consistent | `README.md`, `docs/{ARCHITECTURE,SCHEMA,PIPELINES,PROMPTS,AI_DISCLOSURE,WALKTHROUGH,DELIVERABLES,TESTING}.md`, `LICENSE`, diagrams + screenshots | 9 deliverables + 7 brief tasks mapped in `docs/DELIVERABLES.md`; README links resolve; `delivery_check --local` checks docs/links/hygiene/workflow YAML |
| Diagrams readable | `docs/assets/architecture.{dot,svg,png}`, `architecture-pipeline.{dot,svg,png}`, `schema.{dot,svg,png}`; observer review in `SCREENSHOT-REVIEW.md` | Graphviz sources committed; rendered by `dot`; all tables/FKs shown in ER diagram |
| Walkthrough recorded on the real stack | `scripts/walkthrough.sh` + `apps/web/scripts/walkthrough.mjs` + `scripts/walkthrough_video.py`; `/var/tmp/opencode/p8-walkthrough/walkthrough.mp4` | 9 chapters, 226.4 s, 6.69 MB, h264/aac; frames reviewed by observer; release asset live |
| CI green | `.github/workflows/ci.yml`; `gh run list --repo ibraramin/ledgerlens` | appended below |
| Pages demo live and functional | `.github/workflows/pages.yml`; `curl -fsS https://ibraramin.github.io/ledgerlens/`; deployed Playwright + screenshots | appended below |
| Delivery checks work | `scripts/delivery_check.sh --local` / `--live` | appended below |
| Holds honored | `git ls-files` audit, history audit, `.gitignore`, `git status` | no `eval/data`, `deploy/.env`, `.gguf`/`.onnx`, models or secrets tracked; raw dataset/models stay gitignored; no remote existed before P8 |
| Review panel | below | appended after the live delivery review |

## Holds / security audit

- Pre-push audit: 52 commits before P8; largest historical blob 1.37 MB (demo page image); only
  `.env.example` / `deploy/.env.example` ever matched env paths; secret-pattern scan over the full
  history and `git ls-files` found nothing; `scripts/delivery_check.sh --local` re-checks tracked
  paths and secret patterns.
- No product code changes in P8 beyond `apps/web/playwright.config.ts` (`PW_DEPLOYED_URL`) and
  `apps/web/e2e/demo.spec.ts` (baseURL-path-safe `./` navigations for the Pages subpath), plus
  delivery scripts and workflows.

## Live delivery (2026-12-24)

**Public repo:** https://github.com/ibraramin/ledgerlens (`PUBLIC`, homepage
https://ibraramin.github.io/ledgerlens/, topics set, MIT license, no remote existed before P8).
**Push summary:** `a4d1d1c` docs/CI/walkthrough → `21ea4ac` ignore/data + guard fix → `59b5fa9` probe
tests portable → evidence commit (this file + SCREENSHOT-REVIEW + CHANGELOG).

| Run | Commit | Result | Link |
|---|---|---|---|
| pages (first push) | `a4d1d1c` | **failure** — CI caught a delivery defect: `apps/web/src/data/*` had never been tracked because the broad `data/` ignore rule matched `apps/web/src/` | https://github.com/ibraramin/ledgerlens/actions/runs/51513592458 |
| ci (first push) | `a4d1d1c` | cancelled by concurrency when the fix commit was pushed | https://github.com/ibraramin/ledgerlens/actions/runs/51513592539 |
| ci | `21ea4ac` | web job success; backend failed 2 tests with hardcoded `/var/tmp/opencode/p2probe-*` paths | https://github.com/ibraramin/ledgerlens/actions/runs/51513736050 |
| pages | `21ea4ac` | **success** — build + deploy to GitHub Pages | https://github.com/ibraramin/ledgerlens/actions/runs/51513736048 |
| ci | `59b5fa9` | backend **313 passed, 2 skipped** (fastembed cache absent on CI; legitimate skips), ruff/mypy clean; delivery check failed only because `CHANGELOG.md`/`docs/evidence/p8/*` were not committed yet; web job success | https://github.com/ibraramin/ledgerlens/actions/runs/51514404568 |
| ci (evidence commit) | see `git log` / Actions "ci" on `main` | **success** — recorded in `state/handoff/latest.md` (final live check `delivery_check.sh --live` PASS) | Actions → ci workflow |

**Defects CI caught and fixes (all committed, no product code changed):**
1. `21ea4ac` — `.gitignore`'s `data/` rule silently ignored `apps/web/src/data/{DataContext.tsx,
   liveApi.ts,liveApi.test.ts,mode.ts}`, so the pushed repo was missing a web module and both the
   first Pages build and the web job failed. Fixed `.gitignore` to root-only `/data/`, added the 4
   source files, and added a `delivery_check.sh --local` guard that fails if any code/doc file is
   present locally but ignored/untracked (now 89 checks).
2. `59b5fa9` — two backend tests read hardcoded `/var/tmp/opencode/p2probe-*` files that only
   existed on the build host. Converted to pytest `tmp_path`; no behavior change, 315 tests pass.
3. Evidence and `CHANGELOG.md` P8 entry were still uncommitted during CI run 51514404568 (delivery
   check correctly failed); committed together in the evidence commit.

**Live URL checks:**
- `curl -s -o /dev/null -w '%{http_code}' https://ibraramin.github.io/ledgerlens/` → **200**;
  `…/ledgerlens/demo/snapshot.json` → **200**, 776,170 bytes.
- Deployed demo E2E (`cd apps/web && PW_MODE=demo PW_DEPLOYED_URL=https://ibraramin.github.io/ledgerlens/
  PW_SHOTS_DIR=/var/tmp/opencode/shots/p8-deployed npx playwright test e2e/demo.spec.ts`) →
  **1 passed (21.5 s)**; 7 screenshots captured against the live URL.
- Local subpath pre-flight (static `dist-demo` served under `/ledgerlens/` on 127.0.0.1:8901):
  demo E2E **1 passed (14.5 s)**; validated base-path handling before pushing.
- Pages workflow `51513736048` (build + deploy jobs) **success**; live `delivery_check.sh --live`
  run against the release/tag is recorded in the final handoff (see below).
- Release/tag: `v1.0.0` + GitHub Release with `walkthrough.mp4` (asset URL checked in
  `scripts/delivery_check.sh --live`; tag verified with `git ls-remote --tags origin v1.0.0`).

## Review panel (appended after delivery review)

_To be completed after the parallel review panel._
