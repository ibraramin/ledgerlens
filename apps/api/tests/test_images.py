from __future__ import annotations

import io
from pathlib import Path

import pytest
from conftest import (
    FIXTURE_EXIF_JPG,
    FIXTURE_SCANNED_JPG,
    FIXTURE_SCANNED_PNG,
    FIXTURE_SCANNED_TIFF,
    HOSTILE_DIR,
)
from PIL import Image

from ledgerlens.config import get_settings
from ledgerlens.pipeline.errors import PipelineError
from ledgerlens.pipeline.images import load_image_pages


def test_load_single_page_images() -> None:
    settings = get_settings()
    for path in (FIXTURE_SCANNED_PNG, FIXTURE_SCANNED_JPG):
        pages, meta = load_image_pages(path, settings)
        assert len(pages) == 1
        assert pages[0].page_no == 1
        assert pages[0].png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        assert pages[0].width == 1275 and pages[0].height == 1650
        assert meta["frames"] == 1


def test_multi_frame_tiff() -> None:
    pages, meta = load_image_pages(FIXTURE_SCANNED_TIFF, get_settings())
    assert len(pages) == 2
    assert meta["frames"] == 2
    assert [page.page_no for page in pages] == [1, 2]
    assert pages[0].width == 1275 and pages[0].height == 1650


def test_exif_orientation_is_applied() -> None:
    pages, _meta = load_image_pages(FIXTURE_EXIF_JPG, get_settings())
    assert len(pages) == 1
    page = pages[0]
    # Stored pixels are 1650x1275 (rotated); EXIF orientation 6 restores 1275x1650.
    assert page.width == 1275 and page.height == 1650
    reopened = Image.open(io.BytesIO(page.png_bytes))
    assert reopened.size == (1275, 1650)


def test_pixel_bomb_and_corrupt_images() -> None:
    settings = get_settings()
    with pytest.raises(PipelineError) as bomb:
        load_image_pages(HOSTILE_DIR / "image_bomb.png", settings)
    assert bomb.value.code == "IMAGE_TOO_LARGE"

    with pytest.raises(PipelineError) as corrupt:
        load_image_pages(HOSTILE_DIR / "corrupt.png", settings)
    assert corrupt.value.code == "CORRUPT_FILE"

    # Pixel cap is configurable: a normal image over the cap is rejected.
    tiny = settings.model_copy(update={"max_image_pixels": 100})
    with pytest.raises(PipelineError) as capped:
        load_image_pages(FIXTURE_SCANNED_PNG, tiny)
    assert capped.value.code == "IMAGE_TOO_LARGE"


def test_later_frame_pixel_cap_is_enforced(tmp_path: Path) -> None:
    first = Image.new("L", (300, 300), 255)
    second = Image.new("L", (1500, 1400), 200)
    tiff_path = tmp_path / "two_frames.tiff"
    first.save(tiff_path, save_all=True, append_images=[second], format="TIFF")
    settings = get_settings().model_copy(update={"max_image_pixels": 1_000_000})
    with pytest.raises(PipelineError) as capped:
        load_image_pages(tiff_path, settings)
    assert capped.value.code == "IMAGE_TOO_LARGE"
    assert "frame 2" in capped.value.message


def test_frame_cap() -> None:
    settings = get_settings().model_copy(update={"max_image_frames": 1})
    with pytest.raises(PipelineError) as capped:
        load_image_pages(FIXTURE_SCANNED_TIFF, settings)
    assert capped.value.code == "IMAGE_TOO_LARGE"
    assert "frames" in capped.value.message
