# Plan 8 — Delivery: docs, public repo, Pages demo, walkthrough, final gates

- **Owner:** orchestrator · **Status:** DONE (2026-12-24) · **Est:** 5–6 h
- **North-star link:** brief Deliverables 1–9; “AMAZING” presentation for hiring reviewer.
- **Spec refs:** §17 traceability matrix, ADR-0004, NORTH-STAR metrics.

## Scope
- Docs: `README.md` (hero pitch, feature list, architecture diagram, quickstart Docker + local dev,
  demo link, screenshots/GIF, measured metrics summary, repo map, license, disclosure link);
  `docs/ARCHITECTURE.md` (+ exported SVG/PNG diagram, request/pipeline sequence, scaling notes);
  `docs/SCHEMA.md` (ER diagram + data dictionary + index rationale); `docs/PIPELINES.md` (formats,
  OCR preprocessing, tiered extraction, validation rules table, reconciliation); `docs/TESTING.md`;
  `docs/AI_DISCLOSURE.md` (how AI assistance was used, tools, human verification, prompt ownership);
  `docs/PROMPTS.md` (all production prompts + versions + design rationale); `docs/WALKTHROUGH.md`
  (script, timestamps, links); `docs/openapi.json`; LICENSE (MIT for code; dataset licenses noted).
- Public demo: build demo snapshot (`VITE_DEMO=true`), GitHub Actions Pages workflow, verify live
  URL returns 200 and pages load (screenshots via Playwright on the deployed URL); README demo
  link + snapshot banner; demo snapshot includes representative docs (review queue, findings,
  low-confidence, search, reconcile example, Excel/CSV doc, failed job).
- Public repo: `gh repo create ibraramin/ledgerlens --public` + push (ask founder at session start);
  repo settings description/topics; CI badge; releases/tag `v1.0.0`; ensure no secrets/large dataset
  blobs in history (`git ls-files` audit, `.gitignore` verified, dataset licenses).
- Walkthrough video: script covering problem → live upload (batch) → queue → detail + evidence
  overlay → correction + revalidation → review queue → search (hybrid) → reconcile → jobs/retry →
  eval numbers → architecture; record (founder records or scripted Playwright/ffmpeg capture to be
  decided with founder); upload unlisted/Drive/YouTube; link in README + WALKTHROUGH.md.
- Submission checklist vs brief deliverables 1–9 + Tasks 1–7 mapped to evidence; final full CI green;
  final parallel review panel (≥2 reviewer + ≥2 requirements lanes on whole deliverable); handoff
  with signposts; tag commit.

## Refined decisions (founder-approved 2026-12-24)

- **Public repo:** create and push `ibraramin/ledgerlens` (public) from local `main`; enable GitHub
  Actions CI and Pages (source = GitHub Actions); tag `v1.0.0` + GitHub Release.
- **Demo:** static `VITE_DEMO=true` Pages snapshot only (ADR-0004); no hosted live backend.
- **Walkthrough:** scripted Playwright capture (1440×900, visible cursor + chapter captions) of the
  **real local compose stack** (hybrid extraction with host llama.cpp when available, fastembed
  embeddings) + `espeak-ng` synthesized narration + ffmpeg H.264/AAC assembly; MP4 attached to
  Release `v1.0.0` as `walkthrough.mp4`; poster committed at `docs/assets/walkthrough-poster.jpg`.
- **Docs set (new):** `README.md` rewrite, `docs/{ARCHITECTURE,SCHEMA,PIPELINES,PROMPTS,
  AI_DISCLOSURE,WALKTHROUGH,DELIVERABLES}.md`, Graphviz diagrams
  `docs/assets/{architecture,architecture-pipeline,schema}.{dot,svg,png}`, committed screenshots
  under `docs/assets/screenshots/`, `LICENSE` (MIT for code; datasets not redistributed), updated
  `docs/TESTING.md` CI section. **Code changes limited to delivery:** `apps/web/playwright.config.ts`
  (`PW_DEPLOYED_URL` for deployed-demo E2E), `scripts/delivery_check.{sh,py}`,
  `scripts/walkthrough.sh`, `scripts/walkthrough_video.py`, `apps/web/scripts/walkthrough.mjs`,
  `.github/workflows/{ci,pages}.yml`.
- **North star:** founder confirmed the draft and authorized updating the founder-owned
  `Current stage`/status lines (`confirmed 2026-12-24`; Plans 1–7 complete → P8 in progress).
- **License:** MIT for project code; public datasets/models remain under their own licenses and
  are not redistributed.

## DoD (runnable)
```bash
bash scripts/gates/task-gate.sh \
  "bash scripts/api_checks.sh" \
  "bash scripts/web_checks.sh" \
  "bash scripts/e2e.sh" \
  "bash scripts/delivery_check.sh --local" \
  "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md" \
  "python3 scripts/render_benchmarks.py --report eval/reports/perf-20261224-051746.json --doc docs/BENCHMARKS.md --check"
# post-push / post-release:
WALKTHROUGH_VIDEO=/var/tmp/opencode/p8-walkthrough/walkthrough.mp4 bash scripts/delivery_check.sh --local
bash scripts/delivery_check.sh --live
git status --porcelain
git ls-remote --tags origin v1.0.0
```
Expected exit 0 for every command. Screenshot gate: deployed-demo Playwright screenshots +
walkthrough poster/frames observed by `@observer`; CI and Pages runs green on `main`.

## Weakest assumption / alternative
- **Weakest:** GitHub-hosted CI reproduces the backend suite on first push (ParadeDB PG19 + Redis
  service containers on ports 5433/6380, `uv` environment) and Pages serves the `dist-demo` build
  correctly under `/ledgerlens/`. Mitigations: validate the Pages subpath locally and keep
  workflows minimal; fallback: run the suite inside the job via `docker compose` (the same
  `scripts/api_checks.sh`) instead of service containers; if subpath assets fail, set the demo
  `base` to `/ledgerlens/`.
- **Alternative rejected:** local evidence only with no Actions/Pages — weaker against the
  north-star “public demo + green CI” and directly checkable by a hiring reviewer.

## Blast radius / revert
- **Touches:** public GitHub repo `ibraramin/ledgerlens` (history + `main`), GitHub Pages site
  `https://ibraramin.github.io/ledgerlens/`, tag/release `v1.0.0` + walkthrough asset; local docs,
  workflows, scripts, LICENSE. No product code changes (only Playwright deployed-URL config hook).
- **Risk tier: R3** (public, irreversible history). Push only after local gate PASS and founder
  confirmation; pre-push audit checks secrets/datasets/models.
- **Revert (only with founder approval):** pre-push `git reset --hard 237a36d` or per-task
  `git revert <sha>`; post-push `gh repo edit ibraramin/ledgerlens --visibility private`
  (or `gh repo delete ibraramin/ledgerlens --yes` if deletion is explicitly confirmed),
  `gh release delete v1.0.0 --yes`, `git push origin :refs/tags/v1.0.0`, `git remote remove origin`.

## DoD
`task-gate.sh`: full backend+frontend test suites; `curl -fsS <pages-url>` 200; `docs/DELIVERABLES.md`
checklist all checked with links/paths; CI latest run green (gh run list); `git status` clean;
tag pushed. Exit 0. Screenshot of deployed demo observed.

## Acceptance
- A stranger can: open repo → understand in 2 min → click live demo → run `docker compose up` and
  reproduce the flow → read actual metrics → watch walkthrough. All 9 deliverables exist and are linked.
- No secrets, no unlicensed data, no TODO placeholders in deliverables.

## Close evidence (2026-12-24)
- **Final local gate PASS 6/6** at delivery tip `8ecba20`:
  `/var/tmp/opencode/gates/gate-20261224-111443.log` (`api_checks` 315 tests 53.16 s + ruff/mypy
  clean; `web_checks` 326 tests / 26 files + live/demo builds; `e2e.sh` live 10 passed + demo 1
  passed, 24 screenshots; `delivery_check.sh --local` 89 checks incl. walkthrough ffprobe; eval
  report drift OK; benchmark report drift OK).
- **Public repo + CI + Pages:** https://github.com/ibraramin/ledgerlens (public, homepage
  https://ibraramin.github.io/ledgerlens/). CI run `51515936620` **success** @`8ecba20`
  (backend 313 passed + 2 legit fastembed skips; web green); Pages run `51513736048` success
  @`21ea4ac`; live index 200, `demo/snapshot.json` 200 (776,170 B, 10 docs); deployed-demo E2E
  1 passed (21.5 s) + observer addendum PASS.
- **Walkthrough + release:** `walkthrough.mp4` 226.44 s / 7,011,618 B, 1440×900 h264 + aac,
  sha256 `ef19ea0a…` (local == release asset); poster t=74.1 s; 9-chapter guide
  `docs/WALKTHROUGH.md`; observer PASS (local + deployed). Tag/release `v1.0.0` at `8ecba20`
  (re-cut after round-1 fixes; initial `0323e76` tag deleted; asset unchanged).
- **Live check:** `scripts/delivery_check.sh --live` **PASS (102 checks)** at `8ecba20`.
- **CI-caught delivery defects fixed:** ignored `apps/web/src/data/*` restored (`/data/` root-only
  ignore + guard, `21ea4ac`); host-path probe tests moved to `tmp_path` (`59b5fa9`);
  evidence/CHANGELOG committed (`0323e76`). History kept transparent in
  `docs/evidence/p8/VERIFICATION.md`.
- **Panel:** round 1 — R1 CHANGES_REQUESTED (3 blocking doc/state items → fixed `8ecba20`),
  R2 APPROVE, Q1 APPROVE, Q2 APPROVE. Post-fix re-review on `2193262` — R1 APPROVE, R2 APPROVE,
  R3 APPROVE, Q3 CHANGES_REQUESTED (only missing final-CI citation / pending close wording) →
  fixed in close commit (CI `51517056930` green @`2193262` recorded; state/handoff/context/README/
  NORTH-STAR/CHANGELOG finalized; zero unresolved blockers). Verdict tables in
  `docs/evidence/p8/VERIFICATION.md`; the final live check `delivery_check.sh --live` is re-run at
  the close commit and reported in the close session output (this handoff records the `2193262`
  result).
