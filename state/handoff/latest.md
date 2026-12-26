# Session handoff — 2026-12-26 (submission polish: currency fix + needs-review clarity + Kokoro walkthrough; Windows parked)

## Objective (this session)
Interview-submission finishing touches, founder-approved: (1) remove `dashboard.png` from README,
(2) embed walkthrough video (GitHub user-attachment bare URL — founder drag-upload), (3) replace
espeak TTS with a realistic voice (Kokoro chosen), (4) fix misleading frontend "errors" on good
extractions (founder chose both copy + currency bug). Windows support explicitly parked by founder
(B3/B6 deferred; Wine BLOCKED record stands). Status: all done — (2) via founder-directed blob
embed (MP4 committed in repo, poster links GitHub file player; user-attachment API returned 422).

## Phase / plan
- Phase: **P8-complete** · Submission polish committed on `main` (`84d0205` polish +
  `8fc516c` state) + this blob-embed close-out, pushed to origin per founder instruction:
  currency ISO fix, frontend needs-review copy, Kokoro TTS dispatch/render, README hero removal
  + poster blob link, state updates.
- North-star: Linux/RTX 3050 pin unchanged; Windows Tier B remains beyond it and parked.

## Decisions made (append-only; full list in `state/session-state.json`)
- Frontend fix = copy + currency bug (no severity/blocking-policy changes — eval semantics kept).
- Voice = Kokoro-82M `af_heart` (Apache-2.0 weights, kokoro-onnx official ONNX export, isolated
  `/var/tmp` venv; Piper avoided — GPL engine/per-voice license risk). Default engine stays espeak.
- Video embed ~~= GitHub user-attachment bare URL; mp4 NOT committed~~ **superseded at close-out
  by founder-directed blob embed:** Kokoro MP4 committed at `docs/assets/walkthrough.mp4`, README
  poster links the blob player (see Risks). Release asset `v1.0.0` (espeak render) untouched/frozen.
- `dashboard.png` removed from README hero only; file kept (delivery_check still requires it).

## Risks / open questions
- **README embed via blob link (founder-directed):** Kokoro MP4 committed at
  `docs/assets/walkthrough.mp4` (7,310,965 B, sha256 `4491551e…909be`); README poster links the
  GitHub blob file page (native player). No user-attachment upload was performed (API 422 needs a
  browser session); founder may swap in a bare attachment URL later. Release MP4 (espeak) untouched.
- Kokoro intelligibility machine-unverified (no whisper locally); durations/RMS + identical video
  MD5 verified. Uppercase-prose currency precedence in `_detect_currency` is pre-existing (R1).
- Pre-existing line-items table right-edge clipping at narrow viewport (screenshot gate, untouched).
- Polish + close-out commits pushed to origin per founder instruction (verify tip in git log).

## Blockers
- **None.** The founder upload step is superseded by the blob embed (see Risks); no upload pending.
- Panel: R1/R2/Q1/Q2 all APPROVED, zero blockers (Q1 nit + R1 count claim fixed at close-out:
  181 codes verified by import). Screenshot gate PASS (vision inspected both shots).

## Next actions (ordered, first action explicit)
1. **Done:** README blob embed + push per founder instruction (see Risks). Optional later:
   swap poster target for a user-attachment bare URL if founder uploads via browser.
2. Optional on founder say-so: nothing else pending for submission.
3. (Parked) B3/B6 Windows-host verification per `docs/WINDOWS.md` — resume only when revived.

## Uncommitted files
- Blob-embed close-out on `main` (on top of polish commits `84d0205`+`8fc516c`): new
  `docs/assets/walkthrough.mp4`, README poster-blob link, state/handoff/context corrections.
  (Polish burst itself: 20 tracked files + RESEARCH.md, committed `84d0205`/`8fc516c`.)
- Local-only artifacts never committed: Kokoro venv/models under `/var/tmp/opencode/`,
  gate logs `/var/tmp/opencode/submission-polish/`, screenshots
  `/var/tmp/opencode/shots/submission-polish/` (the MP4 itself is now committed in-repo).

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
| Upload API blocked → blob embed | curl user-attachments upload (gh token) HTTP **422**; founder then directed orchestrator edit+push → MP4 committed `docs/assets/walkthrough.mp4`, README poster blob-linked | **Done** (user-attachment URL optional future swap) |

## Screenshots / artifacts
- Gate shots: `/var/tmp/opencode/shots/submission-polish/detail-needs-review.png`,
  `detail-findings.png` (vision PASS; claim→evidence above).
- Kokoro render: `docs/assets/walkthrough.mp4` in-repo (copy of
  `/var/tmp/opencode/p8-walkthrough-kokoro/walkthrough.mp4`); narration/wavs/models in
  `/var/tmp/opencode/walkthrough-tts/` (local-only).
- Research record: `docs/evidence/submission-polish/RESEARCH.md` (committed with polish).

## Previous burst (closed 2026-12-26) — Wine/Bottles BLOCKED recorded @ `4378fab`
pwsh 7.7.1/.NET 11 failed to start under Wine 11.23/Bottles 67.12; no `.ps1` parsed/executed;
founder accepted BLOCKED, record-only (logs `/var/tmp/opencode/tierb-wine/REPORT.md`). Tier B
B1+B2+B4 merged locally to `main` earlier (`1b832a4`, not pushed); ADR-0007 proposed.

## Next session signposts
- Branch/tip: **`main` @ polish `84d0205` + state `8fc516c` + this blob-embed close-out**,
  pushed to origin per founder instruction; `feat/windows-tierb@c767ee5` kept; tag
  `v1.0.0` untouched; Windows parked.
- State: `state/session-state.json` (appended: polish decision/risk/next/artifact;
  `last_updated` 2026-12-26) · Handoff: `state/handoff/latest.md` · Context:
  `docs/activeContext.md` · Research: `docs/evidence/submission-polish/RESEARCH.md`.
- Evidence: `/var/tmp/opencode/submission-polish/{api_checks,web_checks,delivery}.log`;
  `/var/tmp/opencode/shots/submission-polish/*.png`;
  `/var/tmp/opencode/p8-walkthrough-kokoro/walkthrough.mp4`.
- First action: submission is ready; optional user-attachment URL swap if founder uploads via
  browser. Holds unchanged: never commit
  `.env`/keys/datasets/models/logs (the committed `docs/assets/walkthrough.mp4` is the sole
  exception); no force-push; no tag/release ops; do not edit
  `docs/NORTH-STAR.md` (founder-only) or P7 rendered block in `docs/EVALUATION.md`; no
  Windows-support claims until a real Windows-host run passes.
