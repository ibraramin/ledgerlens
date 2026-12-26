# Walkthrough — LedgerLens (recorded working application)

Owner: orchestrator · **Video:** [walkthrough.mp4](https://github.com/ibraramin/ledgerlens/releases/download/v1.0.0/walkthrough.mp4)
(GitHub Release `v1.0.0`, 3:46, 1440×900, H.264/AAC, 6.69 MB) · **Poster:**
`docs/assets/walkthrough-poster.jpg` · **Static demo:** https://ibraramin.github.io/ledgerlens/

This is a scripted walkthrough recorded on **2026-12-24** against the **real local Docker Compose
stack** (isolated project `ledgerlens-walkthrough`): nginx-served React SPA (`:8088`), FastAPI
(`:8000`), Celery default + dedicated `llm` worker, PostgreSQL 19 on ParadeDB 0.28.3 with
`pg_search` BM25 + `pgvector`, Redis 7, host-native `llama-server` with Qwen3-4B-Instruct-2507
Q4_K_M, and fastembed `embeddinggemma-300m` + `bge-reranker-base`. No cloud APIs are involved.

## Chapters

| Time | Chapter | What the recording shows |
|---|---|---|
| 00:00–00:29 | 01 · Sign in to LedgerLens | Real JWT login (`/login` → dashboard); empty-stack dashboard status "Healthy / Ready"; the app shell and navigation. |
| 00:29–00:54 | 02 · Upload a mixed batch | One batch of five fixtures: `sample_invoice.pdf`, `incomplete_slip.pdf`, `scanned_invoice.png`, `flat_invoices.csv`, `hostile/truncated.pdf`. Independent per-file validation and background processing; four complete, `truncated.pdf` ends `failed` with `UNREADABLE_PDF` (structured error, batch continues). |
| 00:55–01:21 | 03 · Extraction and evidence overlay | Opening `sample_invoice.pdf`: PDF.js viewer, extracted fields, confidence chips and source links; clicking **Total** highlights the source bbox in the rendered invoice. |
| 01:21–01:46 | 04 · Correction, revalidation and audit history | Editing `customer_name`, entering a reason, saving (new extraction version `manual`), history tab showing **Version 2** + `extraction.updated` audit event and original Version 1 `deterministic`. |
| 01:47–02:10 | 05 · Review queue and blocking findings | Queue preview for `incomplete_slip.pdf` ("No data extracted", blocking finding); **Approve** is rejected with "Open findings block approval"; keyboard shortcut help (`?`). |
| 02:10–02:33 | 06 · Keyword, semantic and hybrid search | Query `INV-2026-0042`: keyword BM25, hybrid and semantic modes; result card with status chips, matched page link, score breakdown; hybrid + `has-findings` filter. |
| 02:33–02:56 | 07 · Reconcile a PDF invoice against a CSV ledger | `sample_invoice.pdf` vs `flat_invoices.csv`: field-by-field diff (partial match), mismatch reasons, line-item comparison and cross-document finding notice. |
| 02:56–03:15 | 08 · Background jobs and structured failures | Jobs table (succeeded + failed rows with durations/attempts); failed job detail dialog for `truncated.pdf` showing `UNREADABLE_PDF`, "Could not open PDF file", and Retry/Reprocess actions. |
| 03:15–03:46 | 09 · Dashboard, settings and measured results | Settings (session/auth info, API-token card), live dashboard KPIs/status, and a closing title card with the measured P7 results and repo/demo links. |

Channel-only details of this recording (not benchmark claims): the hybrid run processed the batch
with the local Qwen tier — job durations observed were 3.7 s (`sample_invoice.pdf`), 9.8 s
(`incomplete_slip.pdf`), 17.0 s (`scanned_invoice.png`), 0.3 s (`flat_invoices.csv`), and 18 ms for
the rejected `truncated.pdf`. The walkthrough deliberately shows a deterministic-invoice correction
and a blocked approval rather than executing a retry; rerun/reprocess behavior is covered by
`apps/web/e2e/live.spec.ts` and the backend tests.

## How it was recorded

- **Capture:** `apps/web/scripts/walkthrough.mjs` — Playwright Chromium, headless, viewport and
  video 1440×900; injects a chapter caption lower-third and a visible cursor marker; performs the
  scripted real-UI journey. Chapter timings are written to `timings.json`.
- **Narration:** `scripts/walkthrough_video.py prepare` renders each chapter script and measures
  its duration; the recorder holds each chapter for its narration length. The engine is selected
  by `LL_TTS_ENGINE`: `espeak` (default, used for the released recording: `espeak-ng`, voice
  `en-us`, 160 wpm, stdlib only) or `kokoro` (Kokoro-82M neural voice via `kokoro-onnx`; see
  [Neural narration](#neural-narration-kokoro-82m)). The espeak path is unchanged and needs no
  extra packages.
- **Assembly:** `scripts/walkthrough_video.py assemble` places each narration clip at its recorded
  chapter start, encodes H.264/AAC (yuv420p, 25 fps, CRF 23, faststart) with ffmpeg and extracts the
  poster from the settled document-detail frame.
- **Orchestration:** `bash scripts/walkthrough.sh` starts the isolated stack (`ledgerlens-walkthrough`),
  starts `llama-server` if needed (stops it and tears the stack down afterwards), records, assembles
  and copies the poster to `docs/assets/walkthrough-poster.jpg`. Outputs live under
  `/var/tmp/opencode/p8-walkthrough/` (`walkthrough.mp4`, `walkthrough-poster.jpg`, `timings.json`,
  `narration/`, `video/`, `compose/compose.walkthrough.yml`); log
  `/var/tmp/opencode/p8-walkthrough.log`.

**Prerequisites to re-record:** Docker Engine + Compose v2, local models via
`bash scripts/setup_models.sh --all` (~6.6 GB into `~/models/ledgerlens`), `espeak-ng`, `ffmpeg`,
Node 22 with `apps/web` dependencies installed (`npm ci`) and Playwright Chromium
(`npx playwright install chromium`). The recording stack binds local ports (8000, 8088, 5433, 6380,
8081), so stop any other LedgerLens stack first.

```bash
bash scripts/walkthrough.sh
# verify the encoded artifact (streams, duration, size)
WALKTHROUGH_VIDEO=/var/tmp/opencode/p8-walkthrough/walkthrough.mp4 bash scripts/delivery_check.sh --local
```

## Neural narration (Kokoro-82M)

`LL_TTS_ENGINE=kokoro` swaps narration synthesis to the Apache-2.0 **Kokoro-82M v1.0** model
without touching capture or assembly:

- **Engine:** [`kokoro-onnx`](https://pypi.org/project/kokoro-onnx/) (0.7.0) in an isolated venv;
  ONNX Runtime CPU, 24 kHz mono PCM16 WAV per chapter.
- **Voice:** `af_heart` (American English female; the model card grades it **A** overall, the
  highest of the 11 af voices). `LL_KOKORO_VOICE` overrides it.
- **Model files:** the official `hexgrad/Kokoro-82M` repository publishes PyTorch weights only, so
  the ONNX export and the compiled voice bank come from the `kokoro-onnx` model release:
  `https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx`
  (sha256 `7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5`) and
  `.../model-files-v1.0/voices-v1.0.bin`
  (sha256 `bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d`).

```bash
python3 -m venv /var/tmp/opencode/walkthrough-tts/venv
/var/tmp/opencode/walkthrough-tts/venv/bin/pip install kokoro-onnx soundfile
# place kokoro-v1.0.onnx + voices-v1.0.bin in /var/tmp/opencode/walkthrough-tts/models/
# (override with LL_KOKORO_MODEL / LL_KOKORO_VOICES; also LL_KOKORO_VOICE / LL_KOKORO_LANG / LL_KOKORO_SPEED)

LL_TTS_ENGINE=kokoro /var/tmp/opencode/walkthrough-tts/venv/bin/python \
  scripts/walkthrough_video.py prepare --out /var/tmp/opencode/p8-walkthrough-kokoro/narration

python3 scripts/walkthrough_video.py assemble \
  --narration /var/tmp/opencode/p8-walkthrough-kokoro/narration/narration.json \
  --timings /var/tmp/opencode/p8-walkthrough/timings.json \
  --video-dir /var/tmp/opencode/p8-walkthrough/video \
  --out /var/tmp/opencode/p8-walkthrough-kokoro/walkthrough.mp4 \
  --poster /var/tmp/opencode/p8-walkthrough-kokoro/walkthrough-poster.jpg
```

The existing screen capture (`video/*.webm`) and `timings.json` are reused; each narration is
placed at its chapter start + 0.25 s. At speed 1.0 every chapter fits its recorded window
(tightest slack 2.85 s), so no time-stretching is applied. The commands above render the
Kokoro alternate take; the existing `espeak` release asset is unchanged — the Kokoro render is a
separate, reproducible take under `/var/tmp/opencode/p8-walkthrough-kokoro/` (not the file
attached to the release).

## Verification evidence

- `ffprobe`: video h264 1440×900 25 fps + audio aac 22.05 kHz mono; duration 226.44 s; size
  7,011,618 bytes; audio present (mean volume −22.0 dB, max −1.7 dB).
- Poster: 1440×900 (158 KB) showing the invoice with Total evidence overlay and extracted fields.
- Sampled frames (10 chapter/end-card frames) and poster were reviewed by `@observer`; saved in
  `docs/evidence/p8/SCREENSHOT-REVIEW.md`. Frames are kept under
  `/var/tmp/opencode/p8-walkthrough/frames/` (not committed).
- The MP4 is attached to GitHub Release `v1.0.0` as `walkthrough.mp4`; the live release URL is
  checked by `scripts/delivery_check.sh --live` (README and DELIVERABLES link it).
- The UI journey itself (login, upload, correction, review, search, reconcile, jobs, tokens) is
  covered by Playwright E2E (`scripts/e2e.sh`); the deployed static demo is covered by
  `e2e/demo.spec.ts` run against the Pages URL.

## Honest notes

- The video is a **scripted recording of the real application**; it is not a benchmark and does
  not show every feature (e.g. rerank stays off by default, admin stats and exports are covered in
  docs/tests, not in the video).
- Narration is synthesized speech; the chapter timings are those of this recorded run.
- The static Pages demo is a snapshot with an in-browser API shim, not the backend; the video shows
  the live backend stack.
