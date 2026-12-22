"""Accepted upload formats: extension → kind/MIME + magic-byte signature checks.

Kept dependency-free so the API process does not import OCR/CV libraries just to validate uploads.
"""

from __future__ import annotations

EXTENSION_FORMAT: dict[str, str] = {
    ".pdf": "pdf",
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".tif": "image",
    ".tiff": "image",
    ".xlsx": "spreadsheet",
    ".xls": "spreadsheet",
    ".csv": "spreadsheet",
}

EXTENSION_MIME: dict[str, str] = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
}

SUPPORTED_EXTENSIONS = tuple(sorted(EXTENSION_FORMAT))

_PDF_MAGIC = b"%PDF-"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_TIFF_MAGIC = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")
_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

_KNOWN_BINARY_MAGIC = (_PDF_MAGIC, _PNG_MAGIC, _JPEG_MAGIC, *_TIFF_MAGIC, _ZIP_MAGIC, _OLE_MAGIC)


def format_for_extension(extension: str) -> str | None:
    ext = extension.lower()
    if not ext.startswith("."):
        ext = f".{ext}"
    return EXTENSION_FORMAT.get(ext)


def mime_for_extension(extension: str) -> str | None:
    ext = extension.lower()
    if not ext.startswith("."):
        ext = f".{ext}"
    return EXTENSION_MIME.get(ext)


def magic_matches(extension: str, head: bytes) -> bool:
    """Validate a file head (first >= 8 bytes if available) against its extension."""
    ext = extension.lower()
    if not ext.startswith("."):
        ext = f".{ext}"
    if ext == ".pdf":
        return head.startswith(_PDF_MAGIC)
    if ext == ".png":
        return head.startswith(_PNG_MAGIC)
    if ext in (".jpg", ".jpeg"):
        return head.startswith(_JPEG_MAGIC)
    if ext in (".tif", ".tiff"):
        return any(head.startswith(magic) for magic in _TIFF_MAGIC)
    if ext == ".xlsx":
        return head.startswith(_ZIP_MAGIC)
    if ext == ".xls":
        return head.startswith(_OLE_MAGIC)
    if ext == ".csv":
        # CSV has no signature; reject content that clearly belongs to a binary format.
        return not any(head.startswith(magic) for magic in _KNOWN_BINARY_MAGIC)
    return False
