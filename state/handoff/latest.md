# Session handoff — 2026-12-26 (submission polish: currency fix + needs-review clarity + Kokoro walkthrough; Windows parked)

## Objective (this session)
Interview-submission finishing touches, founder-approved: (1) remove `dashboard.png` from README,
(2) embed walkthrough video (GitHub user-attachment bare URL — founder drag-upload), (3) replace
espeak TTS with a realistic voice (Kokoro chosen), (4) fix misleading frontend "errors" on good
extractions (founder chose both copy + currency bug). Windows support explicitly parked by founder
(B3/B6 deferred; Wine BLOCKED record stands). Status: (4)+(3) done and gate-green, (1) done,
(2) file ready pending founder browser upload (API upload returned 422 — needs web session).

## Phase / plan
- Phase: **P8-complete** · Uncommitted polish diff on `main` @ `4378fab` (ahead of origin by 8,
  not pushed): currency ISO fix, frontend needs-review copy, Kokoro TTS dispatch/render, README
  hero removal + placeholder, state updates.
- North-star: Linux/RTX 3050 pin unchanged; Windows Tier B remains beyond it and parked.

## Decisions made (append-only; full list in `state/session-state.json`)
- Frontend fix = copy + currency bug (no severity/blocking-policy changes — eval semantics kept).
- Voice = Kokoro-82M `af_heart` (Apache-2.0 weights, kokoro-onnx official ONNX export, isolated
  `/var/tmp` venv; Piper avoided — GPL engine/per-voice license risk). Default engine stays espeak.
- Video embed = GitHub user-attachment bare URL on its own README line (founder method); mp4 is
  NOT committed to the repo. Release asset `v1.0.0` (espeak render) untouched/frozen.
- `dashboard.png` removed from README hero only; file kept (delivery_check still requires it).

## Risks / open questions
- **README embed pending founder upload** of `/var/tmp/opencode/p8-walkthrough-kokoro/walkthrough.mp4`
  (7,310,965 B, sha256 `4491551e…909be`) via README editor drag-and-drop; then bare URL replaces
  the `WALKTHROUGH_ATTACHMENT_URL` placeholder comment at README top. Until then README links the
  espeak release MP4 — two renders exist, disclosed in docs/WALKTHROUGH.md + state.
- Kokoro intelligibility machine-unverified (no whisper locally); durations/RMS + identical video
  MD5 verified. Uppercase-prose currency precedence in `_detect_currency` is pre-existing (R1).
- Pre-existing line-items table right-edge clipping at narrow viewport (screenshot gate, untouched).
- 8+ local commits unpushed; push on founder say-so before submission.

## Blockers
- **None for the polish burst** except the founder upload step (external, 2 min browser action).
- Panel: R1/R2/Q1/Q2 all APPROVED, zero blockers (Q1 nit + R1 count claim fixed at close-out:
  181 codes verified by import). Screenshot gate PASS (vision inspected both shots).

## Next actions (ordered, first action explicit)
1. **Founder drag-uploads the Kokoro MP4** in the GitHub README editor, pastes the bare
   `user-attachments/assets/…` URL → orchestrator inserts it on its own line at README top
   (replacing placeholder), reruns `delivery_check.sh --local`, commits.
2. Optional on founder say-so: push `main` to origin before interview submission.
3. (Parked) B3/B6 Windows-host verification per `docs/WINDOWS.md` — resume only when revived.

## Uncommitted files
- Polish burst on `main` (on top of `4378fab`): 20 tracked modified files + untracked
  `docs/evidence/submission-polish/RESEARCH.md` (apps/api currency, apps/web copy/tests/e2e,
  scripts/walkthrough_video.py, docs/WALKTHROUGH.md, README.md, state + context + this handoff).
- Local-only artifacts never committed: Kokoro MP4 + venv/models under `/var/tmp/opencode/`,
  gate logs `/var/tmp/opencode/submission-polish/`, screenshots
  `/var/tmp/opencode/shots/submission-polish/`.

## Verification table (claim → evidence)
| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| API checks green | `bash scripts/api_checks.sh` — `/var/tmp/opencode/submission-polish/api_checks.log` | ruff+mypy clean, **392 passed**, exit **0** (Q2 verified) |
| Web checks green | `bash scripts/web_checks.sh` — `web_checks.log` | **WEB CHECKS OK**, 339 tests, exit **0** |
| Delivery checks | `bash scripts/delivery_check.sh --local` (orchestrator + Q2 rerun) | **DELIVERY CHECK OK (84 checks)**, exit **0** |
| Screenshot gate | demo build detail shots `/var/tmp/opencode/shots/submission-polish/detail-{needs-review,findings}.png` + vision inspection | Banner "Extraction completed… not a processing failure" visible; reads succeeded+pending; **PASS** |
| Kokoro MP4 valid | ffprobe/sha256 on `/var/tmp/opencode/p8-walkthrough-kokoro/walkthrough.mp4` (orchestrator + Q2) | h264+aac, 226.44 s, 7,310,965 B, sha256 `4491551e…909be`; original espeak MP4 sha unchanged |
| Currency count | `uv run python -c "from ledgerlens.pipeline.normalize import CURRENCY_CODES; print(len(...))"` | **181** unique (corrected from 176 claim) |
| Panel R1/R2/Q1/Q2 | lane verdicts (correctness / holds / verbatim / evidence) | **APPROVED ×4**, zero blockers; nits fixed (count, WALKTHROUGH wording) |
| JSON state valid | `python3 -m json.tool state/session-state.json` | exit **0** |
| Upload API blocked | curl user-attachments upload (gh token) | HTTP **422** (needs browser session) — founder drag-upload is the path |

## Screenshots / artifacts
- Gate shots: `/var/tmp/opencode/shots/submission-polish/detail-needs-review.png`,
  `detail-findings.png` (vision PASS; claim→evidence above).
- Kokoro render: `/var/tmp/opencode/p8-walkthrough-kokoro/walkthrough.mp4` (local-only until
  founder uploads as attachment); narration/wavs/models in `/var/tmp/opencode/walkthrough-tts/`.
- Research record: `docs/evidence/submission-polish/RESEARCH.md` (committed with polish).

## Previous burst (closed 2026-12-26) — Wine/Bottles BLOCKED recorded @ `4378fab`
pwsh 7.7.1/.NET 11 failed to start under Wine 11.23/Bottles 67.12; no `.ps1` parsed/executed;
founder accepted BLOCKED, record-only (logs `/var/tmp/opencode/tierb-wine/REPORT.md`). Tier B
B1+B2+B4 merged locally to `main` earlier (`1b832a4`, not pushed); ADR-0007 proposed.

## Next session signposts
- Branch/tip: **`main` @ `4378fab` + uncommitted submission-polish diff**; ahead of
  `origin/main` (8 at `4378fab`), **not pushed**; `feat/windows-tierb@c767ee5` kept; tag
  `v1.0.0` untouched; Windows parked.
- State: `state/session-state.json` (appended: polish decision/risk/next/artifact;
  `last_updated` 2026-12-26) · Handoff: `state/handoff/latest.md` · Context:
  `docs/activeContext.md` · Research: `docs/evidence/submission-polish/RESEARCH.md`.
- Evidence: `/var/tmp/opencode/submission-polish/{api_checks,web_checks,delivery}.log`;
  `/var/tmp/opencode/shots/submission-polish/*.png`;
  `/var/tmp/opencode/p8-walkthrough-kokoro/walkthrough.mp4`.
- First action: **founder uploads Kokoro MP4 via GitHub README editor drag-and-drop**, paste bare
  URL here → insert at README top, delivery_check, commit. Holds unchanged: never commit
  `.env`/keys/datasets/models/logs/mp4; no force-push; no tag/release ops; do not edit
  `docs/NORTH-STAR.md` (founder-only) or P7 rendered block in `docs/EVALUATION.md`; no
  Windows-support claims until a real Windows-host run passes.
