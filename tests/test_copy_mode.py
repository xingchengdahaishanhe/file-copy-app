"""Tests for the copy-mode decision table."""
from __future__ import annotations

import time

from copyapp import CopyMode, FileEntry, decide_copy_mode


def test_fresh_when_dst_missing():
    src = "/tmp/a.bin"
    dst = "/tmp/missing.bin"
    assert decide_copy_mode(src_exists=True, src_size=10, src_mtime=100.0,
                            dst_exists=False,
                            ignore_mtime=False) == CopyMode.OVERWRITE


def test_skip_when_sizes_equal():
    assert decide_copy_mode(src_exists=True, src_size=10, src_mtime=100.0,
                            dst_exists=True, dst_size=10, dst_mtime=100.0,
                            ignore_mtime=False) == CopyMode.SKIP


def test_resume_when_dst_smaller():
    assert decide_copy_mode(src_exists=True, src_size=10, src_mtime=100.0,
                            dst_exists=True, dst_size=4, dst_mtime=100.0,
                            ignore_mtime=False) == CopyMode.APPEND


def test_overwrite_when_dst_larger():
    assert decide_copy_mode(src_exists=True, src_size=10, src_mtime=100.0,
                            dst_exists=True, dst_size=20, dst_mtime=100.0,
                            ignore_mtime=False) == CopyMode.OVERWRITE


def test_overwrite_when_src_mtime_newer():
    assert decide_copy_mode(src_exists=True, src_size=10, src_mtime=200.0,
                            dst_exists=True, dst_size=10, dst_mtime=100.0,
                            ignore_mtime=False) == CopyMode.OVERWRITE


def test_size_only_when_ignore_mtime_and_sizes_equal():
    assert decide_copy_mode(src_exists=True, src_size=10, src_mtime=200.0,
                            dst_exists=True, dst_size=10, dst_mtime=100.0,
                            ignore_mtime=True) == CopyMode.SKIP


def test_fileentry_construction():
    e = FileEntry(src_path="/x", dst_path="/y", size=5, mtime=1.0, file_id=7)
    assert e.src_path == "/x" and e.dst_path == "/y" and e.size == 5
    assert e.mtime == 1.0 and e.file_id == 7