"""Content-addressed blob storage (Plan 1: local filesystem volume)."""

from __future__ import annotations

import contextlib
import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from .config import get_settings

CHUNK_SIZE = 1024 * 1024
# Postgres advisory lock serialising blob GC against upload commits/reuse.
BLOB_GC_LOCK_KEY = 817263541


class StorageError(Exception):
    pass


class FileTooLarge(StorageError):
    pass


@dataclass
class StagedFile:
    temp_path: Path
    sha256: str
    size_bytes: int


class BlobStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _blobs_dir(self) -> Path:
        return self.root / "blobs"

    def stage(self, stream: BinaryIO, max_bytes: int) -> StagedFile:
        """Stream to a temp file while hashing; enforces ``max_bytes``."""
        self._blobs_dir().mkdir(parents=True, exist_ok=True)
        tmp_dir = self.root / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"{uuid.uuid4().hex}.part"
        digest = hashlib.sha256()
        size = 0
        try:
            with open(tmp_path, "wb") as out:
                while True:
                    chunk = stream.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        raise FileTooLarge("File exceeds maximum allowed size")
                    digest.update(chunk)
                    out.write(chunk)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return StagedFile(temp_path=tmp_path, sha256=digest.hexdigest(), size_bytes=size)

    def commit(self, staged: StagedFile, extension: str) -> str:
        """Move a staged file into its content-addressed path; return relative path."""
        ext = extension.lstrip(".").lower() or "bin"
        rel = Path("blobs") / staged.sha256[:2] / f"{staged.sha256}.{ext}"
        dest = self.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            # Reuse refreshes mtime so the orphan GC grace check treats it as live.
            with contextlib.suppress(OSError):
                os.utime(dest, None)
            staged.temp_path.unlink(missing_ok=True)
        else:
            os.replace(staged.temp_path, dest)
        return rel.as_posix()

    def resolve(self, rel_path: str) -> Path:
        root = self.root.resolve()
        candidate = (self.root / rel_path).resolve()
        if root != candidate and root not in candidate.parents:
            raise StorageError("Invalid storage path")
        return candidate

    @staticmethod
    def delete_temp(staged: StagedFile) -> None:
        staged.temp_path.unlink(missing_ok=True)


def get_blob_store() -> BlobStore:
    return BlobStore(get_settings().storage_dir)
