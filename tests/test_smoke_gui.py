"""Headless smoke test for MainWindow."""
from __future__ import annotations

import os
import sys

import pytest

from PySide6.QtWidgets import QApplication

from copyapp import MainWindow


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


def test_main_window_boots_without_exception(qapp, tmp_path, monkeypatch):
    src = tmp_path / "src"; src.mkdir()
    dst = tmp_path / "dst"
    (src / "hello.txt").write_bytes(b"hello")
    win = MainWindow()
    try:
        # Use Qt signals/slots synchronously without entering the event loop
        win.set_src(str(src))
        win.set_dst(str(dst))
        win.set_concurrency(2)
        win.start()  # kicks off scan + engine
        # wait synchronously
        assert win.wait_until_done(timeout=10_000)
        statuses = win.engine().status_by_file_id()
        assert any(v in {"done", "skipped"} for v in statuses.values())
    finally:
        win.shutdown_and_close()
