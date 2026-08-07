"""Cross-platform file copy application with PySide6 GUI."""
from __future__ import annotations

from dataclasses import dataclass
import enum


__all__ = ["CopyMode", "FileEntry", "decide_copy_mode", "compute_hash"]


class CopyMode(enum.Enum):
    """How the engine should treat an existing destination file."""
    SKIP = "skip"
    APPEND = "append"
    OVERWRITE = "overwrite"


@dataclass
class FileEntry:
    src_path: str
    dst_path: str
    size: int
    mtime: float
    file_id: int


def decide_copy_mode(
    *,
    src_exists: bool,
    src_size: int,
    src_mtime: float,
    dst_exists: bool,
    dst_size: int | None = None,
    dst_mtime: float | None = None,
    ignore_mtime: bool = False,
) -> CopyMode:
    """Apply the §4 decision table from the design spec.

    Returns one of: CopyMode.SKIP, CopyMode.APPEND, CopyMode.OVERWRITE.
    Caller passes src/dst existence + sizes/mtimes; this function does no IO.
    """
    if not src_exists:
        raise ValueError("source does not exist")
    if not dst_exists:
        return CopyMode.OVERWRITE
    if dst_size is None or dst_mtime is None:
        raise TypeError("dst_size and dst_mtime are required when dst_exists=True")
    if not ignore_mtime and dst_mtime is not None and src_mtime > dst_mtime:
        return CopyMode.OVERWRITE
    if dst_size == src_size:
        return CopyMode.SKIP
    if dst_size < src_size:
        return CopyMode.APPEND
    return CopyMode.OVERWRITE


import hashlib


def compute_hash(path: str, chunk_size: int = 1024 * 1024) -> str:
    """Return the SHA-256 hex digest of a file, streaming in `chunk_size` blocks."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()
