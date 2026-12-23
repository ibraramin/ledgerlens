"""Local OCR adapter (Plan 2): RapidOCR ONNX on CPU with preprocessing.

- Preprocessing (OpenCV): EXIF handled by the image loader, then grayscale, adaptive upscale for
  low-DPI/small images, deskew (minAreaRect), light denoise when noise is detected.
- Block aggregation: OCR text lines become blocks with normalized bbox + confidence; the page
  text is rebuilt as y-grouped, gap-aware rows so column tables stay regex-parseable (same
  reconstruction idea as the digital PDF text path).
- Page-parallel execution through a spawn process pool sized by ``LL_OCR_WORKERS`` (one
  onnxruntime thread per process); single-page work stays in-process.
- Per-page results are cached by page-image hash (``processed_cache``) via the injected cache.
"""

from __future__ import annotations

import atexit
import hashlib
import importlib.metadata
import logging
import math
import multiprocessing as mp
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import cv2
import numpy as np

from ..config import Settings, get_settings
from ..pipeline.errors import PipelineError

logger = logging.getLogger(__name__)

OCR_PIPELINE_VERSION = "ocr-v2"
ENGINE_NAME = "rapidocr"


def _engine_version() -> str:
    try:
        return str(importlib.metadata.version("rapidocr"))
    except Exception:  # noqa: BLE001 - metadata unavailable in some packaged contexts
        return "unknown"


ENGINE_VERSION = _engine_version()


class OcrEngine(Protocol):
    name: str

    def recognize(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
        """Return OCR lines: ``{"text", "x0", "y0", "x1", "y1", "conf"}`` in pixel coords."""


@dataclass
class OcrPageInput:
    page_no: int
    png_bytes: bytes
    width: int
    height: int
    dpi: float | None = None


class OcrPageCache(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...

    def put(self, key: str, value: dict[str, Any]) -> None: ...


# --------------------------------------------------------------------------- engine


class RapidOcrEngine:
    name = ENGINE_NAME

    def __init__(self, threads: int | None = None) -> None:
        params: dict[str, Any] = {"Global.log_level": "error"}
        if threads is not None:
            params["EngineConfig.onnxruntime.intra_op_num_threads"] = threads
            params["EngineConfig.onnxruntime.inter_op_num_threads"] = 1
        # Import lazily: keeps module import light and lets workers set env first.
        from rapidocr import RapidOCR

        self._engine = RapidOCR(params=params)

    def recognize(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
        result = self._engine(image_bgr)
        txts = getattr(result, "txts", None)
        boxes = getattr(result, "boxes", None)
        scores = getattr(result, "scores", None)
        if not txts or boxes is None:
            return []
        lines: list[dict[str, Any]] = []
        for index, text in enumerate(txts):
            value = str(text).strip()
            if not value:
                continue
            quad = np.asarray(boxes[index], dtype=float)
            xs = quad[:, 0]
            ys = quad[:, 1]
            conf = float(scores[index]) if scores is not None and index < len(scores) else None
            lines.append(
                {
                    "text": value,
                    "x0": float(xs.min()),
                    "y0": float(ys.min()),
                    "x1": float(xs.max()),
                    "y1": float(ys.max()),
                    "conf": round(conf, 4) if conf is not None else None,
                }
            )
        return lines


_engine: OcrEngine | None = None
_engine_lock = threading.Lock()


def get_ocr_engine(settings: Settings | None = None) -> OcrEngine:
    """Process-wide OCR engine singleton (tests monkeypatch this for a fake engine)."""
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                settings = settings or get_settings()
                engine_name = settings.ocr_engine.lower()
                if engine_name not in ("rapidocr", ENGINE_NAME):
                    raise RuntimeError(f"OCR engine '{engine_name}' is not available")
                _engine = RapidOcrEngine()
    return _engine


def reset_ocr_engine() -> None:
    global _engine
    with _engine_lock:
        _engine = None


# --------------------------------------------------------------------------- preprocessing


def _estimate_dpi(width: int, height: int, dpi_hint: float | None) -> float:
    if dpi_hint and 30.0 <= dpi_hint <= 1200.0:
        return float(dpi_hint)
    # Assume a letter/A4-ish page (8.5 in) for a rough resolution estimate.
    return round(width / 8.5, 1)


def detect_skew_angle(gray: np.ndarray) -> float:
    """Estimate the skew angle in degrees via projection-profile variance.

    Returns the rotation (in OpenCV convention, degrees) that maximises the variance of the
    horizontal ink projection; values below 0.5° are treated as no skew. Searches ±10°
    (1° coarse, 0.25° refinement) on a downscaled ink mask.
    """
    height, width = gray.shape[:2]
    if height < 40 or width < 40:
        return 0.0
    ink = (gray < 180).astype(np.float32)
    if float(ink.mean()) < 0.001:
        return 0.0
    scale = min(1.0, 400.0 / width)
    small = cv2.resize(
        ink, (max(1, int(width * scale)), max(1, int(height * scale))), interpolation=cv2.INTER_AREA
    )
    sh, sw = small.shape[:2]

    def score(angle: float) -> float:
        matrix = cv2.getRotationMatrix2D((sw / 2.0, sh / 2.0), float(angle), 1.0)
        rotated = cv2.warpAffine(small, matrix, (sw, sh), flags=cv2.INTER_LINEAR)
        return float(np.var(rotated.sum(axis=1)))

    zero_score = score(0.0)
    best_angle = 0.0
    best_score = zero_score
    for angle in [step * 1.0 for step in range(-10, 11)]:
        value = score(angle)
        if value > best_score:
            best_score = value
            best_angle = angle
    if best_angle != 0.0:
        for delta in (-0.75, -0.5, -0.25, 0.25, 0.5, 0.75):
            candidate = best_angle + delta
            value = score(candidate)
            if value > best_score:
                best_score = value
                best_angle = candidate
    if abs(best_angle) < 0.5 or best_score <= zero_score * 1.01:
        return 0.0
    return round(float(best_angle), 2)


def _rotate(image: np.ndarray, angle: float) -> np.ndarray:
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle, 1.0)
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def preprocess_for_ocr(
    image_bgr: np.ndarray,
    *,
    dpi_hint: float | None = None,
    enabled: bool = True,
    min_width_px: int = 1000,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Light, deterministic preprocessing + page quality metrics."""
    if image_bgr.ndim == 2:
        image_bgr = cv2.cvtColor(image_bgr, cv2.COLOR_GRAY2BGR)
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape[:2]
    blur_variance = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    median = cv2.medianBlur(gray, 3)
    noise_level = float(np.mean(np.abs(gray.astype(np.int16) - median.astype(np.int16))))
    dpi_estimate = _estimate_dpi(width, height, dpi_hint)

    metrics: dict[str, Any] = {
        "input_width": int(width),
        "input_height": int(height),
        "dpi_estimate": dpi_estimate,
        "blur_variance": round(blur_variance, 2),
        "noise_level": round(noise_level, 2),
        "skew_angle": 0.0,
        "upscale": 1.0,
        "denoised": False,
        "preprocessed": False,
    }
    processed = image_bgr
    if not enabled:
        metrics["width"] = int(width)
        metrics["height"] = int(height)
        return processed, metrics

    # 1. Adaptive upscale for small pages (capped at 2x). Low-DPI scans arrive as small
    # pixel dimensions; embedded dpi metadata is often a default (72/96) and is not trusted.
    scale = 1.0
    if width < min_width_px:
        scale = max(scale, min(2.0, min_width_px / float(width)))
    if scale > 1.05:
        scale = round(scale, 3)
        processed = cv2.resize(
            processed, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_CUBIC
        )
        metrics["upscale"] = scale

    # 2. Deskew (on the upscaled grayscale).
    work_gray = cv2.cvtColor(processed, cv2.COLOR_BGR2GRAY)
    angle = detect_skew_angle(work_gray)
    if abs(angle) >= 0.4:
        processed = _rotate(processed, angle)
        metrics["skew_angle"] = angle

    # 3. Light denoise for noisy scans.
    if noise_level >= 8.0:
        processed = cv2.fastNlMeansDenoisingColored(processed, None, 3, 3, 7, 21)
        metrics["denoised"] = True

    out_h, out_w = processed.shape[:2]
    metrics["width"] = int(out_w)
    metrics["height"] = int(out_h)
    metrics["preprocessed"] = True
    if scale != 1.0:
        metrics["dpi_estimate"] = round(dpi_estimate * scale, 1)
    return processed, metrics


# --------------------------------------------------------------------------- result building


def _reconstruct_rows(lines: list[dict[str, Any]]) -> list[str]:
    """Group OCR line boxes into visual rows and rebuild gap-aware text rows."""
    if not lines:
        return []
    ordered = sorted(lines, key=lambda item: ((item["y0"] + item["y1"]) / 2.0, item["x0"]))
    rows: list[dict[str, Any]] = []
    for line in ordered:
        cy = (line["y0"] + line["y1"]) / 2.0
        line_h = max(line["y1"] - line["y0"], 6.0)
        if rows:
            current = rows[-1]
            tolerance = max(5.0, 0.4 * max(line_h, current["max_h"]))
            if abs(cy - current["cy"]) <= tolerance:
                current["items"].append(line)
                current["max_h"] = max(current["max_h"], line_h)
                continue
        rows.append({"cy": cy, "max_h": line_h, "items": [line]})

    out: list[str] = []
    for row in rows:
        items = sorted(row["items"], key=lambda item: item["x0"])
        height = max(row["max_h"], 8.0)
        parts = [items[0]["text"]]
        prev_x1 = items[0]["x1"]
        for item in items[1:]:
            gap = item["x0"] - prev_x1
            if gap > 1.2 * height:
                spaces = min(16, 2 + int(gap / max(height * 0.6, 6.0)))
                parts.append(" " * spaces)
            elif gap > 0.25 * height:
                parts.append(" ")
            parts.append(item["text"])
            prev_x1 = max(prev_x1, item["x1"])
        out.append("".join(parts))
    return out


def _quality_score(mean_conf: float | None, blur_variance: float, dpi_estimate: float) -> float:
    conf = mean_conf if mean_conf is not None else 0.0
    sharpness = min(1.0, max(0.0, blur_variance) / 400.0)
    resolution = min(1.0, max(0.0, dpi_estimate) / 150.0)
    return round(0.75 * conf + 0.15 * sharpness + 0.10 * resolution, 4)


def _build_result(
    lines: list[dict[str, Any]], width: int, height: int, quality: dict[str, Any]
) -> dict[str, Any]:
    rows = _reconstruct_rows(lines)
    text = "\n".join(rows)
    blocks: list[dict[str, Any]] = []
    confidences: list[float] = []
    for line in sorted(lines, key=lambda item: (item["y0"], item["x0"])):
        bbox = [
            round(min(1.0, max(0.0, line["x0"] / width)), 4),
            round(min(1.0, max(0.0, line["y0"] / height)), 4),
            round(min(1.0, max(0.0, line["x1"] / width)), 4),
            round(min(1.0, max(0.0, line["y1"] / height)), 4),
        ]
        blocks.append({"text": line["text"], "bbox": bbox, "conf": line.get("conf")})
        if line.get("conf") is not None:
            confidences.append(float(line["conf"]))
    mean_conf = round(sum(confidences) / len(confidences), 4) if confidences else None
    final_quality = dict(quality)
    final_quality["mean_conf"] = mean_conf
    final_quality["line_count"] = len(blocks)
    score = _quality_score(
        mean_conf,
        float(final_quality.get("blur_variance", 0.0) or 0.0),
        float(final_quality.get("dpi_estimate", 0.0) or 0.0),
    )
    final_quality["score"] = score
    return {
        "text": text,
        "blocks": blocks,
        "mean_conf": mean_conf,
        "quality": final_quality,
        "quality_score": score,
        "source": "ocr",
    }


def _recognize_bgr(
    image_bgr: np.ndarray, engine: OcrEngine, dpi_hint: float | None, settings: Settings
) -> dict[str, Any]:
    processed, metrics = preprocess_for_ocr(
        image_bgr,
        dpi_hint=dpi_hint,
        enabled=settings.ocr_preprocess,
        min_width_px=settings.ocr_min_width_px,
    )
    lines = engine.recognize(processed)
    height, width = processed.shape[:2]
    return _build_result(lines, width, height, metrics)


def recognize_page(
    png_bytes: bytes,
    *,
    dpi_hint: float | None = None,
    settings: Settings | None = None,
    engine: OcrEngine | None = None,
) -> dict[str, Any]:
    """OCR one page image (PNG bytes) in the current process."""
    settings = settings or get_settings()
    array = np.frombuffer(png_bytes, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise PipelineError("CORRUPT_FILE", "Could not decode rendered page image")
    engine = engine or get_ocr_engine(settings)
    return _recognize_bgr(image, engine, dpi_hint, settings)


# --------------------------------------------------------------------------- page-parallel


def _worker_init() -> None:
    # One onnxruntime thread per pool process; avoid BLAS/OMP oversubscription.
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(name, "1")


def _worker_task(payload: tuple[bytes, float | None, dict[str, Any]]) -> dict[str, Any]:
    png_bytes, dpi_hint, settings_dict = payload
    array = np.frombuffer(png_bytes, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise PipelineError("CORRUPT_FILE", "Could not decode rendered page image")
    engine = _WorkerEngineHolder.engine
    settings = _settings_from_dict(settings_dict)
    return _recognize_bgr(image, engine, dpi_hint, settings)


class _WorkerEngineHolder:
    engine: OcrEngine


def _worker_engine_init(threads: int) -> None:
    _worker_init()
    _WorkerEngineHolder.engine = RapidOcrEngine(threads=threads)


def _settings_from_dict(values: dict[str, Any]) -> Settings:
    # Construct a lightweight Settings copy from plain values (no env re-read surprises).
    return Settings(**values)


def _settings_to_dict(settings: Settings) -> dict[str, Any]:
    return {
        "ocr_preprocess": settings.ocr_preprocess,
        "ocr_min_width_px": settings.ocr_min_width_px,
    }


# Persistent OCR process pool (module-level, per Celery worker process): model load and process
# spawn cost is paid once per worker, not per document.
_pool: Any | None = None
_pool_key: tuple[int, int, int] | None = None
_pool_lock = threading.Lock()


def _get_ocr_pool(processes: int, threads: int) -> Any:
    global _pool, _pool_key
    key = (processes, threads, os.getpid())
    with _pool_lock:
        if _pool is not None and _pool_key == key:
            return _pool
        if _pool is not None:
            try:
                _pool.terminate()
                _pool.join()
            except Exception:  # noqa: BLE001 - best effort cleanup of a stale pool
                pass
            _pool = None
            _pool_key = None
        context = mp.get_context("spawn")
        _pool = context.Pool(
            processes=processes, initializer=_worker_engine_init, initargs=(threads,)
        )
        _pool_key = key
        return _pool


def shutdown_ocr_pool() -> None:
    """Terminate the persistent OCR pool (used at exit/tests)."""
    global _pool, _pool_key
    with _pool_lock:
        if _pool is not None:
            try:
                _pool.terminate()
                _pool.join()
            except Exception:  # noqa: BLE001
                pass
        _pool = None
        _pool_key = None


def _atexit_shutdown() -> None:
    shutdown_ocr_pool()


atexit.register(_atexit_shutdown)


def make_cache_key(
    png_bytes: bytes, settings: Settings, dpi_hint: float | None = None
) -> str:
    """Cache key: page image + OCR pipeline/engine versions + preprocessing params + DPI bucket.

    The DPI hint affects only quality metrics today, but it is part of the result payload, so it
    is bucketed into the key to keep cached results faithful.
    """
    digest = hashlib.sha256()
    digest.update(OCR_PIPELINE_VERSION.encode())
    digest.update(b"|")
    digest.update(f"{ENGINE_NAME}:{ENGINE_VERSION}".encode())
    digest.update(b"|")
    digest.update(b"preprocess=1" if settings.ocr_preprocess else b"preprocess=0")
    digest.update(b"|")
    digest.update(f"w={settings.ocr_min_width_px}".encode())
    digest.update(b"|")
    dpi_bucket = int(round((dpi_hint or 0.0) / 25.0))
    digest.update(f"dpi_bucket={dpi_bucket}".encode())
    digest.update(b"|")
    digest.update(png_bytes)
    return "ocr:" + digest.hexdigest()


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.perf_counter() > deadline:
        raise PipelineError("TIMEOUT", "Document processing exceeded the configured timeout")


def _recognize_with_timeout(
    png_bytes: bytes, dpi_hint: float | None, settings: Settings, timeout: float
) -> dict[str, Any]:
    """Run in-process OCR in a daemon thread so a hung engine cannot block the worker."""
    box: dict[str, Any] = {}
    errors: list[BaseException] = []

    def target() -> None:
        try:
            box["result"] = recognize_page(png_bytes, dpi_hint=dpi_hint, settings=settings)
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller thread
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True, name="ledgerlens-ocr-page")
    thread.start()
    thread.join(timeout=max(0.1, timeout))
    if thread.is_alive():
        # The hung call may still hold the shared engine singleton; drop it so later tasks
        # build a fresh engine instead of reusing one that is busy/possibly wedged.
        reset_ocr_engine()
        raise PipelineError(
            "TIMEOUT", f"OCR exceeded the {settings.ocr_page_timeout_s:.0f}s per-page timeout"
        )
    if errors:
        raise errors[0]
    return dict(box["result"])


def run_ocr_pages(
    pages: list[OcrPageInput],
    *,
    settings: Settings | None = None,
    cache: OcrPageCache | None = None,
    deadline: float | None = None,
    on_page_done: Callable[[int], None] | None = None,
) -> dict[int, dict[str, Any]]:
    """OCR pages (cached by page-image hash), page-parallel when multiple misses remain.

    Every miss is bounded by ``ocr_page_timeout_s`` and the optional document ``deadline``:
    pool workers are terminated on timeout, and in-process calls run behind a watchdog thread.
    """
    settings = settings or get_settings()
    results: dict[int, dict[str, Any]] = {}
    misses: list[OcrPageInput] = []
    miss_keys: dict[int, str] = {}

    for page in pages:
        _check_deadline(deadline)
        cache_key = make_cache_key(page.png_bytes, settings, page.dpi)
        miss_keys[page.page_no] = cache_key
        cached = cache.get(cache_key) if cache is not None else None
        if cached is not None:
            results[page.page_no] = cached
            if on_page_done is not None:
                on_page_done(page.page_no)
        else:
            misses.append(page)

    if not misses:
        return results

    processed: dict[int, dict[str, Any]] = {}
    workers = max(1, min(int(settings.ocr_workers), len(misses)))
    # Celery prefork task children are daemonic, and daemonic processes may not spawn
    # the OCR pool's child processes. Fall back to the in-process watchdog path there
    # (still page-parallel across concurrent documents, bounded per page).
    use_pool = (
        workers > 1
        and settings.ocr_engine.lower() == ENGINE_NAME
        and not mp.current_process().daemon
    )
    if not use_pool:
        for page in misses:
            _check_deadline(deadline)
            remaining = settings.ocr_page_timeout_s
            if deadline is not None:
                remaining = min(remaining, deadline - time.perf_counter())
            if remaining <= 0:
                raise PipelineError(
                    "TIMEOUT", "Document processing exceeded the configured timeout"
                )
            processed[page.page_no] = _recognize_with_timeout(
                page.png_bytes, page.dpi, settings, remaining
            )
            if on_page_done is not None:
                on_page_done(page.page_no)
    else:
        _check_deadline(deadline)
        settings_dict = _settings_to_dict(settings)
        threads = max(1, int(settings.ocr_worker_threads))
        pool_processes = max(workers, int(settings.ocr_workers))
        pool = _get_ocr_pool(pool_processes, threads)
        pending = {}
        for page in misses:
            payload = (page.png_bytes, page.dpi, settings_dict)
            pending[page.page_no] = pool.apply_async(_worker_task, (payload,))
        # Batch budget scales with worker waves; the document deadline always caps it.
        waves = math.ceil(len(misses) / max(1, pool_processes))
        batch_deadline = time.perf_counter() + settings.ocr_page_timeout_s * max(1, waves)
        for page in misses:
            now = time.perf_counter()
            effective_deadline = (
                batch_deadline if deadline is None else min(batch_deadline, deadline)
            )
            if now >= effective_deadline:
                shutdown_ocr_pool()
                raise PipelineError(
                    "TIMEOUT", "OCR exceeded the configured per-page timeout budget"
                )
            try:
                result = pending[page.page_no].get(timeout=max(0.1, effective_deadline - now))
            except mp.TimeoutError as exc:
                shutdown_ocr_pool()
                raise PipelineError(
                    "TIMEOUT",
                    f"OCR exceeded the {settings.ocr_page_timeout_s:.0f}s per-page timeout",
                ) from exc
            processed[page.page_no] = result
            if on_page_done is not None:
                on_page_done(page.page_no)

    for page in misses:
        result = processed[page.page_no]
        results[page.page_no] = result
        if cache is not None:
            cache.put(miss_keys[page.page_no], result)
    if processed:
        from ..observability.metrics import OCR_PAGES

        OCR_PAGES.inc(len(processed))
    return results


__all__ = [
    "OcrEngine",
    "OcrPageCache",
    "OcrPageInput",
    "RapidOcrEngine",
    "detect_skew_angle",
    "get_ocr_engine",
    "make_cache_key",
    "preprocess_for_ocr",
    "recognize_page",
    "reset_ocr_engine",
    "run_ocr_pages",
    "shutdown_ocr_pool",
]
