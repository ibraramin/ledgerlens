#!/usr/bin/env python3
"""Prepare narration audio + assemble the Plan 8 walkthrough video.

Subcommands:
  prepare  --out DIR
      Render each chapter's narration into DIR/chNN.wav and write
      DIR/narration.json (ids, titles, texts, wav paths, durations in seconds).
      Engine is chosen by LL_TTS_ENGINE:
        espeak (default)  espeak-ng, voice en-us, 160 wpm (stdlib only)
        kokoro            Kokoro-82M v1.0 neural voice via kokoro-onnx (see
                          prepare_kokoro; needs kokoro-onnx + numpy + soundfile
                          installed in the interpreter running this script)
  assemble --narration FILE --timings FILE --video-dir DIR --out FILE.mp4 --poster FILE.jpg
      Mux the Playwright-recorded WebM with chapter-timed narration into an H.264/AAC MP4
      and extract a poster frame from the document-detail chapter.

The default espeak path uses only the Python standard library plus ffmpeg/ffprobe/espeak-ng.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

SPEED_WPM = 160
PITCH = 45
VOICE = "en-us"
AUDIO_OFFSET_S = 0.25

# Kokoro neural narration (LL_TTS_ENGINE=kokoro). Weights are Apache-2.0 Kokoro-82M v1.0.
KOKORO_MODEL = "/var/tmp/opencode/walkthrough-tts/models/kokoro-v1.0.onnx"
KOKORO_VOICES = "/var/tmp/opencode/walkthrough-tts/models/voices-v1.0.bin"
KOKORO_VOICE = "af_heart"
KOKORO_LANG = "en-us"
KOKORO_SPEED = 1.0

CHAPTERS: list[dict[str, str]] = [
    {
        "id": "intro",
        "title": "Sign in to LedgerLens",
        "text": (
            "Welcome to LedgerLens, an offline AI document intelligence system. It turns invoices, "
            "receipts, scans, spreadsheets and CSV files into validated, searchable and auditable "
            "ledger data. This is the real local stack: FastAPI and Celery workers, PostgreSQL with "
            "ParadeDB and pgvector, Redis, and a React front end. Let us sign in and get started."
        ),
    },
    {
        "id": "upload",
        "title": "Upload a mixed batch",
        "text": (
            "First we upload a mixed batch: a digital PDF invoice, a scanned image, a CSV ledger, "
            "an incomplete slip, and a deliberately corrupted PDF. Each file is validated and "
            "queued independently for background processing. The corrupted file fails with a "
            "structured error code, while the rest of the batch completes."
        ),
    },
    {
        "id": "detail",
        "title": "Extraction and evidence overlay",
        "text": (
            "Here is the extracted invoice. Deterministic parsing and the local Qwen model propose "
            "values, and fusion accepts them only when cited evidence supports them. Clicking a "
            "field highlights its source region in the PDF viewer. Supplier, invoice number, dates, "
            "totals and line items are all captured with confidence scores and audit evidence."
        ),
    },
    {
        "id": "correct",
        "title": "Correct a field and keep the audit trail",
        "text": (
            "Extraction is never taken on trust. When a reviewer edits a field, LedgerLens records "
            "a new extraction version, writes an audit event, and re-runs validation. Here we "
            "correct the customer name. The saved correction persists, the document stays "
            "auto-approved, and the History tab shows version two with the extraction dot updated "
            "event."
        ),
    },
    {
        "id": "review",
        "title": "Review queue and blocking findings",
        "text": (
            "The review queue lists documents with open findings. Approving a document while a "
            "blocking finding is open is rejected with a conflict, and the preview explains why. "
            "Keyboard navigation and shortcut help make triage fast. Findings can be ignored only "
            "with a written note, which keeps the audit trail accountable."
        ),
    },
    {
        "id": "search",
        "title": "Keyword, semantic and hybrid search",
        "text": (
            "Search combines PostgreSQL full text and BM25 keyword matching with vector similarity, "
            "fused by reciprocal rank. Hybrid mode balances both, and an optional reranker can "
            "refine the top results. Filters narrow by status, supplier and findings, and every "
            "result shows why it matched."
        ),
    },
    {
        "id": "reconcile",
        "title": "Reconcile a PDF invoice against a CSV ledger",
        "text": (
            "Reconciliation compares two records field by field: supplier, invoice number, dates, "
            "totals, tax and line items, with tolerances for rounding and fuzzy matching for text. "
            "This invoice against a CSV ledger row shows a partial match, with the exact "
            "differences and line items side by side."
        ),
    },
    {
        "id": "jobs",
        "title": "Background jobs and structured failures",
        "text": (
            "Processing is fully asynchronous. The Jobs page shows queued, running, succeeded and "
            "failed jobs. Opening a failed job shows its stable error code, and a failed job can "
            "be retried, or the batch reprocessed, without losing the original record."
        ),
    },
    {
        "id": "wrapup",
        "title": "Dashboard, settings and measured results",
        "text": (
            "The dashboard shows live KPIs, queue depth and processing volume, while Settings "
            "exposes the active AI providers and API token management. Authentication is on by "
            "default, with short lived access tokens, rotating refresh tokens, scoped API tokens "
            "and rate limits. The README links the evaluation report, architecture, schema and "
            "prompts. Thanks for watching."
        ),
    },
]


def run(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(cmd)}\n{result.stderr[-800:]}")
    return result


def probe_duration(path: Path) -> float:
    result = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ]
    )
    return float(result.stdout.strip())


def prepare(out_dir: Path) -> None:
    engine = os.environ.get("LL_TTS_ENGINE", "espeak").strip().lower() or "espeak"
    if engine == "kokoro":
        prepare_kokoro(out_dir)
        return
    if engine != "espeak":
        raise SystemExit(f"unknown LL_TTS_ENGINE={engine!r} (expected espeak or kokoro)")
    if not shutil.which("espeak-ng"):
        raise SystemExit("espeak-ng not found")
    out_dir.mkdir(parents=True, exist_ok=True)
    chapters: list[dict[str, object]] = []
    for index, chapter in enumerate(CHAPTERS, start=1):
        wav = out_dir / f"ch{index:02d}-{chapter['id']}.wav"
        run(
            [
                "espeak-ng",
                "-v",
                VOICE,
                "-s",
                str(SPEED_WPM),
                "-p",
                str(PITCH),
                "-g",
                "2",
                "-w",
                str(wav),
                chapter["text"],
            ]
        )
        seconds = probe_duration(wav)
        chapters.append(
            {
                "id": chapter["id"],
                "title": chapter["title"],
                "text": chapter["text"],
                "wav": wav.name,
                "seconds": seconds,
            }
        )
        print(f"narration {index:02d} {chapter['id']:<10} {seconds:5.2f}s  {len(chapter['text'].split())} words")
    total = sum(float(c["seconds"]) for c in chapters)
    payload = {"voice": VOICE, "speed_wpm": SPEED_WPM, "chapters": chapters}
    (out_dir / "narration.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"narration total {total:.1f}s -> {out_dir / 'narration.json'}")


def prepare_kokoro(out_dir: Path) -> None:
    """Render each chapter with Kokoro-82M (kokoro-onnx) as 24 kHz mono PCM16 WAVs."""
    try:
        import numpy as np
        import soundfile as sf
        from kokoro_onnx import Kokoro
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise SystemExit(
            "LL_TTS_ENGINE=kokoro needs kokoro-onnx, numpy and soundfile "
            f"in the running interpreter ({exc})"
        ) from exc
    model_path = Path(os.environ.get("LL_KOKORO_MODEL", KOKORO_MODEL))
    voices_path = Path(os.environ.get("LL_KOKORO_VOICES", KOKORO_VOICES))
    voice = os.environ.get("LL_KOKORO_VOICE", KOKORO_VOICE)
    lang = os.environ.get("LL_KOKORO_LANG", KOKORO_LANG)
    speed = float(os.environ.get("LL_KOKORO_SPEED", str(KOKORO_SPEED)))
    for path in (model_path, voices_path):
        if not path.is_file():
            raise SystemExit(f"Kokoro file not found: {path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    kokoro = Kokoro(str(model_path), str(voices_path))
    chapters: list[dict[str, object]] = []
    for index, chapter in enumerate(CHAPTERS, start=1):
        wav = out_dir / f"ch{index:02d}-{chapter['id']}.wav"
        samples, rate = kokoro.create(chapter["text"], voice=voice, speed=speed, lang=lang)
        sf.write(str(wav), np.asarray(samples, dtype=np.float32), rate, subtype="PCM_16")
        seconds = probe_duration(wav)
        chapters.append(
            {
                "id": chapter["id"],
                "title": chapter["title"],
                "text": chapter["text"],
                "wav": wav.name,
                "seconds": seconds,
            }
        )
        print(f"narration {index:02d} {chapter['id']:<10} {seconds:5.2f}s  {len(chapter['text'].split())} words")
    total = sum(float(c["seconds"]) for c in chapters)
    payload = {
        "engine": "kokoro-onnx",
        "model": model_path.name,
        "voice": voice,
        "lang": lang,
        "speed": speed,
        "chapters": chapters,
    }
    (out_dir / "narration.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"narration total {total:.1f}s -> {out_dir / 'narration.json'}")


def find_video(video_dir: Path, timings: dict[str, object]) -> Path:
    recorded = timings.get("videoPath")
    if isinstance(recorded, str) and Path(recorded).is_file():
        return Path(recorded)
    candidates = sorted(video_dir.glob("*.webm"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise SystemExit(f"no recorded .webm found in {video_dir}")
    return candidates[0]


def assemble(
    narration_path: Path, timings_path: Path, video_dir: Path, out_path: Path, poster_path: Path
) -> None:
    narration = json.loads(narration_path.read_text(encoding="utf-8"))
    timings = json.loads(timings_path.read_text(encoding="utf-8"))
    narr_by_id = {str(c["id"]): c for c in narration["chapters"]}
    timed_chapters = timings["chapters"]
    video = find_video(video_dir, timings)
    video_duration = probe_duration(video)

    # Read every narration wav, confirm identical PCM format, build a silent timeline.
    clips: list[tuple[float, bytes]] = []
    params: tuple[int, int, int] | None = None
    for chapter in timed_chapters:
        entry = narr_by_id.get(str(chapter["id"]))
        if entry is None:
            raise SystemExit(f"no narration for chapter {chapter['id']!r}")
        wav_path = narration_path.parent / str(entry["wav"])
        with wave.open(str(wav_path), "rb") as wav_file:
            current = (wav_file.getframerate(), wav_file.getnchannels(), wav_file.getsampwidth())
            if params is None:
                params = current
            elif current != params:
                raise SystemExit(f"narration format mismatch for {wav_path}: {current} vs {params}")
            frames = wav_file.readframes(wav_file.getnframes())
        clips.append((float(chapter["start"]) + AUDIO_OFFSET_S, frames))
    if params is None:
        raise SystemExit("no chapters recorded")
    rate, channels, width = params
    frame_bytes = channels * width
    last_end = max(float(c["end"]) for c in timed_chapters)
    total_seconds = max(video_duration, last_end + 1.2) + 0.15
    total_frames = int(total_seconds * rate)
    buffer = bytearray(total_frames * frame_bytes)

    for start_seconds, frames in clips:
        start_frame = max(0, int(start_seconds * rate))
        start_byte = start_frame * frame_bytes
        end_byte = min(len(buffer), start_byte + len(frames))
        if end_byte > start_byte:
            buffer[start_byte:end_byte] = frames[: end_byte - start_byte]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    audio_path = out_path.parent / "narration-track.wav"
    with wave.open(str(audio_path), "wb") as wav_out:
        wav_out.setnchannels(channels)
        wav_out.setsampwidth(width)
        wav_out.setframerate(rate)
        wav_out.writeframes(bytes(buffer))

    run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video),
            "-i",
            str(audio_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "25",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    )

    # Poster frame: the settled end of the document-detail chapter (PDF with bbox overlay and
    # extracted fields visible after scrolling back to the top).
    poster_time = 10.0
    for chapter in timed_chapters:
        if chapter["id"] == "detail":
            poster_time = float(chapter["end"]) - 6.5
            break
    poster_time = min(poster_time, max(0.0, probe_duration(out_path) - 1.0))
    poster_path.parent.mkdir(parents=True, exist_ok=True)
    run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{poster_time:.2f}",
            "-i",
            str(out_path),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(poster_path),
        ]
    )

    duration = probe_duration(out_path)
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"assembled {out_path} ({duration:.1f}s, {size_mb:.2f} MB, src video {video.name} {video_duration:.1f}s)")
    print(f"poster    {poster_path} (t={poster_time:.1f}s, {poster_path.stat().st_size} bytes)")
    for chapter in timed_chapters:
        entry = narr_by_id[str(chapter["id"])]
        print(
            f"  {str(chapter['id']):<10} video {float(chapter['start']):6.1f}-{float(chapter['end']):6.1f}s  "
            f"narration {float(entry['seconds']):5.1f}s  {entry['title']}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--out", type=Path, required=True)
    asm = sub.add_parser("assemble")
    asm.add_argument("--narration", type=Path, required=True)
    asm.add_argument("--timings", type=Path, required=True)
    asm.add_argument("--video-dir", type=Path, required=True)
    asm.add_argument("--out", type=Path, required=True)
    asm.add_argument("--poster", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.out)
    else:
        assemble(args.narration, args.timings, args.video_dir, args.out, args.poster)
    return 0


if __name__ == "__main__":
    sys.exit(main())
