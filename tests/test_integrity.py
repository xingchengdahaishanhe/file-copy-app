"""End-to-end integrity: when verify is on, mutated dst triggers a recopy."""
from __future__ import annotations

import os
import time

import pytest

from copyapp import CopyEngine, CopyMode, FileEntry, _Signals


def test_verify_after_copy_requeues_when_hash_mismatch(qtbot, tmp_path):
    src = tmp_path / "src"; src.mkdir()
    dst = tmp_path / "dst"
    src_file = src / "x.bin"
    src_file.write_bytes(os.urandom(1024 * 1024))

    # Pre-create dst with WRONG content so verify will fail.
    dst.mkdir()
    dst_file = dst / "x.bin"
    dst_file.write_bytes(b"\x00" * (1024 * 1024))

    signals = _Signals()
    eng = CopyEngine(dst_root=str(dst), signals=signals)
    eng.set_verify_after_copy(True)
    try:
        entry = FileEntry(
            src_path=str(src_file), dst_path=str(dst_file),
            size=src_file.stat().st_size, mtime=src_file.stat().st_mtime,
            file_id=42,
        )
        # Forcing OVERWRITE means we don't take the SKIP/APPEND path; verify
        # then runs on the dst and sees mismatch → engine requeues → OVERWRITE.
        from copyapp import CopyMode as _CM
        eng._dispatched_modes = {42: _CM.OVERWRITE}
        eng._pending = [entry]
        eng._status[42] = "pending"
        eng.start()
        assert eng.wait_for_idle(timeout=10_000)
        assert eng.status_by_file_id()[42] in {"done", "verifying-done"}
        # The dst must match src after the run.
        assert open(dst_file, "rb").read() == open(src_file, "rb").read()
    finally:
        eng.shutdown(wait=True)


def test_verify_converges_after_retry(qtbot, tmp_path, monkeypatch):
    """When the post-copy content still mismatches src, the engine must NOT loop."""
    from copyapp import CopyEngine, FileEntry, CopyMode, _Signals

    src = tmp_path / "src"; src.mkdir()
    dst = tmp_path / "dst"
    src_file = src / "x.bin"
    src_file.write_bytes(os.urandom(1024 * 1024))
    dst.mkdir()
    dst_file = dst / "x.bin"
    dst_file.write_bytes(b"\x00" * (1024 * 1024))  # wrong content

    # Make copy_one_file a no-op so dst never matches src.
    import copyapp
    monkeypatch.setattr(copyapp, "copy_one_file", lambda *a, **kw: 0)

    signals = _Signals()
    eng = CopyEngine(dst_root=str(dst), signals=signals)
    eng.set_verify_after_copy(True)
    entry = FileEntry(src_path=str(src_file), dst_path=str(dst_file),
                      size=src_file.stat().st_size, mtime=src_file.stat().st_mtime,
                      file_id=42)
    eng._dispatched_modes = {42: CopyMode.OVERWRITE}
    eng._pending = [entry]
    eng._status[42] = "pending"
    eng.start()

    assert eng.wait_for_idle(timeout=5000), "engine must converge and stop"
    statuses = eng.status_by_file_id()
    assert statuses[42] == "failed", f"expected failed after one retry, got {statuses[42]}"