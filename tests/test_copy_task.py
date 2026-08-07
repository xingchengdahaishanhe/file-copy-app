"""CopyTask wraps copy_one_file and emits Qt signals.

Uses pytest-qt's qtbot fixture to spin up a QApplication.
"""
from __future__ import annotations

import os
import time

import pytest

from copyapp import CopyTask, CopyMode, FileEntry, _Signals  # internal import


@pytest.fixture
def signals():
    return _Signals()


def _make(src_dir, dst_dir, name, payload=b"abc"):
    src = src_dir / name
    src.write_bytes(payload)
    return FileEntry(src_path=str(src), dst_path=str(dst_dir / name),
                     size=len(payload), mtime=src.stat().st_mtime, file_id=1)


def test_copy_task_emits_file_done(qtbot, tmp_path, signals):
    src_dir = tmp_path / "src"; src_dir.mkdir()
    dst_dir = tmp_path / "dst"
    entry = _make(src_dir, dst_dir, "a.bin", payload=b"hello")

    done_payload = {}
    failed_payload = {}

    task = CopyTask(entry, CopyMode.OVERWRITE, signals=signals)
    signals.fileDone.connect(lambda fid, ms: done_payload.__setitem__(fid, ms))
    signals.fileFailed.connect(lambda fid, err: failed_payload.__setitem__(fid, err))

    qtbot.wait_until(lambda: task.run() is None or True, timeout=0)  # no-op synchronizer
    task.run()

    assert done_payload.get(1) is not None
    assert failed_payload == {}
    assert os.path.exists(str(dst_dir / "a.bin"))


def test_copy_task_failure_emits_file_failed(qtbot, tmp_path, signals):
    src_dir = tmp_path / "src"; src_dir.mkdir()
    dst_dir = tmp_path / "dst"; dst_dir.mkdir()
    # Point dst to a path whose parent is a *file*, not a directory — write will fail.
    blocker = dst_dir / "blocker.bin"
    blocker.write_bytes(b"")
    entry = FileEntry(
        src_path=str(src_dir / "a.bin"),
        dst_path=str(blocker / "impossible" / "a.bin"),
        size=4, mtime=time.time(), file_id=9,
    )
    (src_dir / "a.bin").write_bytes(b"data")

    failures = {}
    signals.fileFailed.connect(lambda fid, err: failures.__setitem__(fid, err))

    task = CopyTask(entry, CopyMode.OVERWRITE, signals=signals)
    task.run()

    assert 9 in failures
