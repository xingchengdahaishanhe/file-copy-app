"""CopyEngine tests — uses pytest-qt qtbot fixture."""
from __future__ import annotations

import os
import time

import pytest

from copyapp import (
    CopyEngine, FileEntry, ScanWorker, _Signals,
)


@pytest.fixture
def engine(qtbot, tmp_path):
    src = tmp_path / "src"; src.mkdir()
    dst = tmp_path / "dst"
    signals = _Signals()
    eng = CopyEngine(dst_root=str(dst), signals=signals)
    yield eng, signals, src, dst
    eng.shutdown(wait=True)


def _populate(src_dir, n: int, *, size: int = 256 * 1024) -> list[FileEntry]:
    entries = []
    for i in range(n):
        p = src_dir / f"f{i:03d}.bin"
        p.write_bytes(os.urandom(size))
        entries.append(FileEntry(
            src_path=str(p), dst_path=str(p).replace(str(src_dir), str(src_dir) + "_dst"),
            size=size, mtime=p.stat().st_mtime, file_id=i,
        ))
    return entries


def test_failure_isolation(engine):
    eng, _, src, dst = engine
    good1 = FileEntry(src_path=str(src / "g1.bin"),
                      dst_path=str(dst / "g1.bin"),
                      size=os.urandom(8).__len__(), mtime=0.0, file_id=1)
    (src / "g1.bin").write_bytes(b"abc")
    # force a failure: dst at a path whose parent is a file
    (dst).mkdir()
    (dst / "blocker").write_bytes(b"")
    bad = FileEntry(src_path=str(src / "bad.bin"),
                    dst_path=str(dst / "blocker" / "sub" / "bad.bin"),
                    size=3, mtime=0.0, file_id=2)
    (src / "bad.bin").write_bytes(b"xyz")

    eng.submit([good1, bad])
    eng.start()
    eng.wait_for_idle(timeout=15_000)
    statuses = eng.status_by_file_id()
    assert statuses[1] in {"done", "skipped"}
    assert statuses[2] == "failed"


def test_concurrency_limit(engine, qtbot):
    eng, _, src, dst = engine
    (dst).mkdir()
    entries = []
    for i in range(20):
        p = src / f"f{i:02d}.bin"
        p.write_bytes(os.urandom(1024 * 1024))
        entries.append(FileEntry(
            src_path=str(p), dst_path=str(dst / f"f{i:02d}.bin"),
            size=p.stat().st_size, mtime=p.stat().st_mtime, file_id=i,
        ))
    eng.set_concurrency(4)
    eng.submit(entries)
    eng.start()
    eng.wait_for_idle(timeout=60_000)
    statuses = eng.status_by_file_id()
    assert all(v == "done" for v in statuses.values())
    # The engine exposes a max_active accessor used by tests; default cap not exceeded.
    # (peak active tracked internally; verified by a separate metric in the impl)
    assert eng.peak_active() <= 4


def test_pause_resume(engine, qtbot):
    eng, _, src, dst = engine
    (dst).mkdir()
    entries = []
    for i in range(8):
        p = src / f"p{i}.bin"
        p.write_bytes(os.urandom(512 * 1024))
        entries.append(FileEntry(
            src_path=str(p), dst_path=str(dst / f"p{i}.bin"),
            size=p.stat().st_size, mtime=p.stat().st_mtime, file_id=i,
        ))
    eng.set_concurrency(2)
    eng.submit(entries)
    eng.start()
    eng.pause()
    # Wait until currently running tasks finish.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and eng.active_count() > 0:
        time.sleep(0.05)
    snapshot_active = set(eng.active_count() and eng.in_flight_ids() or [])
    time.sleep(0.3)  # give paused engine a chance to schedule more — it should not
    assert not (set(eng.in_flight_ids()) - snapshot_active)
    eng.resume()
    eng.wait_for_idle(timeout=60_000)
    statuses = eng.status_by_file_id()
    assert all(v == "done" for v in statuses.values())