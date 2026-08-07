"""compute_hash() should stream large files without loading them into memory."""
from __future__ import annotations

import hashlib
import os
import random

import pytest

from copyapp import compute_hash


def test_compute_hash_small_file(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"hello world")
    assert compute_hash(str(f)) == hashlib.sha256(b"hello world").hexdigest()


def test_compute_hash_large_file_streams(tmp_path):
    f = tmp_path / "big.bin"
    payload = bytes(random.randint(0, 255) for _ in range(3_000_000))
    f.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()
    assert compute_hash(str(f), chunk_size=64 * 1024) == expected


def test_compute_hash_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        compute_hash(str(tmp_path / "nope.bin"))