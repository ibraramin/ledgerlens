"""Image ingestion: JPG/PNG/TIFF (multi-page), EXIF orientation, pixel-bomb guard.

Every decoded frame becomes a PNG page image (RGB) fed to the shared OCR path.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from ..config import Settings
from .errors import PipelineError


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


def load_image_pages(
    path: Path | str, settings: Settings
) -> tuple[list[ImagePageInput], dict[str, Any]]:
    """Decode JPG/PNG/TIFF frames into PNG page images with safety caps."""
    try:
        img = Image.open(str(path))
    except Image.DecompressionBombError as exc:
        raise PipelineError("IMAGE_TOO_LARGE", f"Image exceeds the pixel limit: {exc}") from exc
    except (UnidentifiedImageError, OSError) as exc:
        raise PipelineError("CORRUPT_FILE", f"Could not decode image: {exc}") from exc

    try:
        width, height = img.size
        if width <= 0 or height <= 0:
            raise PipelineError("CORRUPT_FILE", "Image has no pixels")
        if width * height > settings.max_image_pixels:
            raise PipelineError(
                "IMAGE_TOO_LARGE",
                f"Image is {width}x{height} ({width * height} pixels); "
                f"maximum is {settings.max_image_pixels}",
            )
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
            try:
                img.seek(index)
                frame = ImageOps.exif_transpose(img)
                if frame is None:
                    frame = img.copy()
                frame = _normalize_frame(frame)
                png_bytes, frame_w, frame_h = _to_png_bytes(frame)
            except PipelineError:
                raise
            except Exception as exc:  # noqa: BLE001 - any decode error is a corrupt image
                raise PipelineError(
                    "CORRUPT_FILE", f"Could not read image frame {index + 1}: {exc}"
                ) from exc
            pages.append(
                ImagePageInput(
                    page_no=index + 1,
                    png_bytes=png_bytes,
                    width=frame_w,
                    height=frame_h,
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
        raise PipelineError("IMAGE_TOO_LARGE", f"Image exceeds the pixel limit: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - decode boundary
        raise PipelineError("CORRUPT_FILE", f"Could not decode image: {exc}") from exc
    finally:
        img.close()
