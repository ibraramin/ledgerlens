from __future__ import annotations

from conftest import FIXTURE_SCANNED_JPG, FIXTURE_SCANNED_PNG

from ledgerlens.pipeline.dedupe import (
    fuzzy_invoice_match,
    hamming_distance,
    is_similar_hash,
    perceptual_hash,
)


def test_perceptual_hash_similarity() -> None:
    png = FIXTURE_SCANNED_PNG.read_bytes()
    jpg = FIXTURE_SCANNED_JPG.read_bytes()
    hash_png = perceptual_hash(png)
    hash_jpg = perceptual_hash(jpg)
    assert hash_png is not None and hash_jpg is not None
    assert hash_png.startswith("dhash-v1:")
    assert perceptual_hash(png) == hash_png  # deterministic
    assert hamming_distance(hash_png, hash_png) == 0
    assert is_similar_hash(hash_png, hash_jpg) is True
    # An unrelated synthetic image is not similar.
    import io

    from PIL import Image

    image = Image.new("RGB", (900, 1200), (255, 255, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    other_hash = perceptual_hash(buffer.getvalue())
    assert other_hash is not None
    assert is_similar_hash(hash_png, other_hash) is False
    # Different algorithm versions are never comparable.
    assert is_similar_hash(hash_png, "dhash-v2:0000000000000000") is False
    assert is_similar_hash(None, hash_png) is False
    assert perceptual_hash(b"not an image") is None


def test_fuzzy_invoice_key_rules() -> None:
    base = {
        "supplier_name_norm": "acmesupplies",
        "invoice_number_norm": "inv100",
        "invoice_date": "2026-01-15",
        "total": 1320.0,
    }
    same_number = dict(base, invoice_number_norm="inv100", total=999.0, invoice_date="2026-02-01")
    assert fuzzy_invoice_match(base, same_number) is True

    same_fuzzy = dict(base, invoice_number_norm="inv200")
    assert fuzzy_invoice_match(base, same_fuzzy) is True

    within_tol = dict(base, invoice_number_norm="inv300", total=1320.01)
    assert fuzzy_invoice_match(base, within_tol) is True
    beyond_tol = dict(base, invoice_number_norm="inv300", total=1321.5)
    assert fuzzy_invoice_match(base, beyond_tol) is False

    different_date = dict(base, invoice_number_norm="inv400", invoice_date="2026-02-01")
    assert fuzzy_invoice_match(base, different_date) is False

    different_supplier = dict(same_fuzzy, supplier_name_norm="othervendor")
    assert fuzzy_invoice_match(base, different_supplier) is False
    missing_supplier = dict(base, supplier_name_norm=None)
    assert fuzzy_invoice_match(missing_supplier, same_fuzzy) is False
