"""copy_one_file() — the engine of resumable, chunked file copying."""
from __future__ import annotations

import hashlib
import os
import random

import pytest

from copyapp import CopyMode, copy_one_file, FileEntry


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(64 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def test_fresh_copy(tmp_src, tmp_dst):
    src = tmp_src / "a.bin"
    payload = os.urandom(2_000_000)
    src.write_bytes(payload)
    entry = FileEntry(src_path=str(src), dst_path=str(tmp_dst / "a.bin"),
                      size=len(payload), mtime=src.stat().st_mtime, file_id=1)
    bytes_done = copy_one_file(entry, mode=CopyMode.OVERWRITE,
                               progress=lambda _id, _b: None,
                               progress_interval=1)
    assert bytes_done == len(payload)
    assert _sha256(str(tmp_dst / "a.bin")) == hashlib.sha256(payload).hexdigest()


def test_resume_appends_to_partial(tmp_src, tmp_dst):
    src = tmp_src / "big.bin"
    payload = os.urandom(5_000_000)
    src.write_bytes(payload)
    dst = tmp_dst / "big.bin"
    tmp_dst.mkdir(parents=True, exist_ok=True)
    # Pre-create dst with the first 2 MiB of valid data, zero-pad the rest
    prefix = payload[: 2 * 1024 * 1024]
    remainder = payload[2 * 1024 * 1024 :]
    with open(dst, "wb") as f:
        f.write(prefix)
        f.write(b"\x00" * (len(payload) - len(prefix)))
    entry = FileEntry(src_path=str(src), dst_path=str(dst),
                      size=len(payload), mtime=src.stat().st_mtime, file_id=2)
    bytes_done = copy_one_file(entry, mode=CopyMode.APPEND,
                               progress=lambda _id, _b: None,
                               progress_interval=1)
    assert bytes_done == len(payload) - len(prefix)
    assert _sha256(str(dst)) == hashlib.sha256(payload).hexdigest()


def test_progress_callback_invoked(tmp_src, tmp_dst, monkeypatch):
    # Tiny chunk_size so we get many callbacks; we override via small file + low interval.
    src = tmp_src / "tiny.bin"
    src.write_bytes(b"abcdef")
    dst = tmp_dst / "tiny.bin"
    calls = []
    entry = FileEntry(src_path=str(src), dst_path=str(dst),
                      size=6, mtime=src.stat().st_mtime, file_id=3)
    copy_one_file(entry, mode=CopyMode.OVERWRITE,
                  progress=lambda fid, b: calls.append((fid, b)),
                  progress_interval=1)
    # Final call must equal the file size for that file_id.
    assert calls[-1] == (3, 6)


def test_skip_does_not_open_source(tmp_src, tmp_dst, monkeypatch):
    src = tmp_src / "sk.bin"
    src.write_bytes(b"abc")
    dst = tmp_dst / "sk.bin"
    tmp_dst.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(b"abc")  # already complete

    real_open = open
    opens = []

    def spy_open(file, *args, **kwargs):
        opens.append(str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", spy_open)

    entry = FileEntry(src_path=str(src), dst_path=str(dst),
                      size=3, mtime=src.stat().st_mtime, file_id=4)
    res = copy_one_file(entry, mode=CopyMode.SKIP,
                        progress=lambda _id, _b: None, progress_interval=1)
    assert res == 0
    assert str(src) not in opens  # src untouched
    assert str(dst) not in opens  # dst untouched
