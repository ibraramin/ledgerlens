"""Image ingestion: JPG/PNG/TIFF (multi-page), EXIF orientation, pixel-bomb guard.

Every decoded frame becomes a PNG page image (RGB) fed to the shared OCR path. Pixel caps are
enforced for every frame (not just the first) and cumulatively across frames.
"""

from __future__ import annotations

import io
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from ..config import Settings
from .errors import PipelineError

logger = logging.getLogger(__name__)


@dataclass
class ImagePageInput:
    page_no: int
    png_bytes: bytes
    width: int
    height: int
    dpi: float | None = None


def _normalize_frame(frame: Image.Image) -> Image.Image:
    if frame.mode in ("RGBA", "LA") or (
        frame.mode == "P" and "transparency" in frame.info
    ):
        rgba = frame.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.split()[-1])
        return canvas
    if frame.mode != "RGB":
        return frame.convert("RGB")
    return frame


def _to_png_bytes(image: Image.Image) -> tuple[bytes, int, int]:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue(), int(image.width), int(image.height)


def _check_pixels(width: int, height: int, settings: Settings, context: str) -> int:
    pixels = width * height
    if pixels <= 0:
        raise PipelineError("CORRUPT_FILE", "Image has no pixels")
    if pixels > settings.max_image_pixels:
        raise PipelineError(
            "IMAGE_TOO_LARGE",
            f"{context} is {width}x{height} ({pixels} pixels); "
            f"maximum is {settings.max_image_pixels}",
        )
    return pixels


def load_image_pages(
    path: Path | str, settings: Settings, deadline: float | None = None
) -> tuple[list[ImagePageInput], dict[str, Any]]:
    """Decode JPG/PNG/TIFF frames into PNG page images with safety caps."""
    try:
        img = Image.open(str(path))
    except Image.DecompressionBombError as exc:
        raise PipelineError("IMAGE_TOO_LARGE", "Image exceeds the pixel limit") from exc
    except (UnidentifiedImageError, OSError) as exc:
        logger.debug("Could not open image %s: %s", path, exc)
        raise PipelineError("CORRUPT_FILE", "Could not decode image") from exc

    try:
        width, height = img.size
        total_pixels = _check_pixels(width, height, settings, "Image")
        frames = int(getattr(img, "n_frames", 1) or 1)
        if frames > settings.max_image_frames:
            raise PipelineError(
                "IMAGE_TOO_LARGE",
                f"Image has {frames} frames; maximum is {settings.max_image_frames}",
            )
        dpi_raw = img.info.get("dpi")
        dpi: float | None = None
        if isinstance(dpi_raw, tuple) and dpi_raw:
            try:
                dpi = float(dpi_raw[0])
            except (TypeError, ValueError):
                dpi = None

        pages: list[ImagePageInput] = []
        for index in range(frames):
            if deadline is not None and time.perf_counter() > deadline:
                raise PipelineError(
                    "TIMEOUT", "Document processing exceeded the configured timeout"
                )
            try:
                img.seek(index)
                frame_w, frame_h = img.size
                # Decompression bombs can hide in later frames of a multi-frame TIFF:
                # re-check every frame before decoding.
                frame_pixels = _check_pixels(
                    frame_w, frame_h, settings, f"Image frame {index + 1}"
                )
                if index > 0:
                    total_pixels += frame_pixels
                if total_pixels > settings.max_total_image_pixels:
                    raise PipelineError(
                        "IMAGE_TOO_LARGE",
                        "Image frames exceed the configured total pixel budget",
                    )
                frame = ImageOps.exif_transpose(img)
                if frame is None:
                    frame = img.copy()
                frame = _normalize_frame(frame)
                png_bytes, out_w, out_h = _to_png_bytes(frame)
            except PipelineError:
                raise
            except Image.DecompressionBombError as exc:
                raise PipelineError(
                    "IMAGE_TOO_LARGE", "Image frame exceeds the pixel limit"
                ) from exc
            except Exception as exc:  # noqa: BLE001 - any decode error is a corrupt image
                logger.debug("Could not read image frame from %s: %s", path, exc)
                raise PipelineError(
                    "CORRUPT_FILE", f"Could not read image frame {index + 1}"
                ) from exc
            pages.append(
                ImagePageInput(
                    page_no=index + 1,
                    png_bytes=png_bytes,
                    width=out_w,
                    height=out_h,
                    dpi=dpi,
                )
            )
        metadata: dict[str, Any] = {
            "format": str(img.format or ""),
            "frames": frames,
            "width": int(width),
            "height": int(height),
            "dpi": dpi,
        }
        return pages, metadata
    except PipelineError:
        raise
    except Image.DecompressionBombError as exc:
        raise PipelineError("IMAGE_TOO_LARGE", "Image exceeds the pixel limit") from exc
    except Exception as exc:  # noqa: BLE001 - decode boundary
        logger.debug("Could not decode image %s: %s", path, exc)
        raise PipelineError("CORRUPT_FILE", "Could not decode image") from exc
    finally:
        img.close()
