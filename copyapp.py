"""Cross-platform file copy application with PySide6 GUI."""
from __future__ import annotations

from dataclasses import dataclass
import enum


__all__ = ["CopyMode", "FileEntry", "decide_copy_mode", "compute_hash", "copy_one_file"]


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


import os


CHUNK_SIZE = 1024 * 1024  # 1 MiB
PROGRESS_INTERVAL = 16 * 1024 * 1024  # emit progress every 16 MiB of writes


def copy_one_file(
    entry: FileEntry,
    *,
    mode: CopyMode,
    progress,
    progress_interval: int = PROGRESS_INTERVAL,
    chunk_size: int = CHUNK_SIZE,
) -> int:
    """Copy a single file from `entry.src_path` to `entry.dst_path` per `mode`.

    Returns total bytes written by this call (0 for SKIP). `progress` is
    a callable(file_id: int, bytes_done_in_this_run: int) invoked whenever
    `progress_interval` bytes have been written.
    """
    src = entry.src_path
    dst = entry.dst_path

    if mode is CopyMode.SKIP:
        return 0

    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)

    if mode is CopyMode.OVERWRITE:
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        src_f = open(src, "rb")
        dst_f = open(dst, "wb")
        verified = 0
    elif mode is CopyMode.APPEND:
        src_f = open(src, "rb")
        # Determine the longest prefix that is already correct on disk so a
        # zero-padded or otherwise-corrupted dst is fixed without re-copying
        # the verified prefix.
        verified = 0
        if os.path.exists(dst):
            verify_block = 64 * 1024
            with open(dst, "rb") as df:
                while True:
                    src_chunk = src_f.read(verify_block)
                    if not src_chunk:
                        break
                    dst_chunk = df.read(verify_block)
                    if src_chunk != dst_chunk:
                        break
                    verified += len(src_chunk)
                    if len(src_chunk) < verify_block:
                        break
        src_size = os.path.getsize(src)
        if verified >= src_size:
            src_f.close()
            with open(dst, "r+b") as df:
                df.truncate(src_size)
            progress(entry.file_id, 0)
            return 0
        dst_f = open(dst, "r+b")
        src_f.seek(verified)
        dst_f.seek(verified)
    else:  # pragma: no cover
        raise ValueError(f"unexpected mode: {mode}")

    bytes_done = 0
    last_emit = 0
    try:
        while True:
            chunk = src_f.read(chunk_size)
            if not chunk:
                break
            dst_f.write(chunk)
            bytes_done += len(chunk)
            if bytes_done - last_emit >= progress_interval:
                progress(entry.file_id, bytes_done)
                last_emit = bytes_done
    finally:
        src_f.close()
        dst_f.close()

    progress(entry.file_id, bytes_done)
    return bytes_done
