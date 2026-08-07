"""Cross-platform file copy application with PySide6 GUI."""
from __future__ import annotations

from dataclasses import dataclass
import enum


__all__ = ["CopyMode", "FileEntry", "decide_copy_mode", "compute_hash", "copy_one_file", "scan_folder", "CopyTask", "_Signals", "CopyEngine", "MainWindow"]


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
    if not ignore_mtime and src_mtime > dst_mtime:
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

    if mode is CopyMode.OVERWRITE:
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        _open_src = lambda: open(src, "rb")
        _open_dst = lambda: open(dst, "wb")
        start_offset = 0
    elif mode is CopyMode.APPEND:
        _open_src = lambda: open(src, "rb")
        _open_dst = lambda: open(dst, "r+b")
        # Determine the longest prefix that is already correct on disk so a
        # zero-padded or otherwise-corrupted dst is fixed without re-copying
        # the verified prefix.
        start_offset = 0
        if os.path.exists(dst):
            verify_block = 64 * 1024
            with _open_src() as sf, open(dst, "rb") as df:
                while True:
                    src_chunk = sf.read(verify_block)
                    if not src_chunk:
                        break
                    dst_chunk = df.read(verify_block)
                    if src_chunk != dst_chunk:
                        break
                    start_offset += len(src_chunk)
                    if len(src_chunk) < verify_block:
                        break
        src_size = os.path.getsize(src)
        if start_offset >= src_size:
            # dst already covers src; truncate any trailing garbage and return.
            with open(dst, "r+b") as df:
                df.truncate(src_size)
            progress(entry.file_id, 0)
            return 0
    else:  # pragma: no cover
        raise ValueError(f"unexpected mode: {mode}")

    src_f = _open_src()
    try:
        dst_f = _open_dst()
    except BaseException:
        src_f.close()
        raise
    try:
        if start_offset:
            src_f.seek(start_offset)
            dst_f.seek(start_offset)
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
            dst_f.close()
    finally:
        src_f.close()

    progress(entry.file_id, bytes_done)
    return bytes_done


def scan_folder(src_root: str, dst_root: str, *, start_id: int = 0,
                follow_symlinks: bool = False) -> tuple[list[FileEntry], int]:
    """Walk `src_root`, returning (entries, next_id).

    Each entry's dst_path mirrors the relative path under `dst_root`.
    Symlinks are skipped (they would be ambiguous on cross-platform copies).
    """
    entries: list[FileEntry] = []
    next_id = start_id
    for dirpath, dirnames, filenames in os.walk(src_root, followlinks=follow_symlinks):
        # Filter symlinked dirs from dirnames so walk doesn't follow them.
        dirnames[:] = [d for d in dirnames
                       if not os.path.islink(os.path.join(dirpath, d))]
        for name in filenames:
            src = os.path.join(dirpath, name)
            if os.path.islink(src):
                continue
            st = os.stat(src)
            rel = os.path.relpath(src, src_root)
            dst = os.path.join(dst_root, rel)
            entries.append(FileEntry(
                src_path=src,
                dst_path=dst,
                size=st.st_size,
                mtime=st.st_mtime,
                file_id=next_id,
            ))
            next_id += 1
    return entries, next_id


import time  # noqa: E402

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal  # noqa: E402


class _Signals(QObject):
    """Qt signal hub shared between CopyTask workers and the GUI/engine.

    Lives on the GUI thread so that connections are queued automatically
    across thread boundaries.
    """
    fileProgress = Signal(int, int)        # (file_id, bytes_done_in_run)
    fileDone = Signal(int, int)            # (file_id, took_ms)
    fileFailed = Signal(int, str)          # (file_id, error)


class CopyTask(QRunnable):
    """QRunnable that copies a single file per the selected CopyMode."""

    def __init__(self, entry: FileEntry, mode: CopyMode, *, signals: _Signals):
        super().__init__()
        self._entry = entry
        self._mode = mode
        self._signals = signals

    def run(self) -> None:
        start = time.monotonic()
        try:
            def progress(fid: int, b: int) -> None:
                self._signals.fileProgress.emit(fid, b)

            if self._mode is CopyMode.SKIP:
                took = int((time.monotonic() - start) * 1000)
                self._signals.fileDone.emit(self._entry.file_id, took)
                return

            try:
                copy_one_file(self._entry, mode=self._mode,
                              progress=progress, progress_interval=PROGRESS_INTERVAL)
            except (OSError, IOError) as e:
                self._signals.fileFailed.emit(self._entry.file_id, repr(e))
                return

            took = int((time.monotonic() - start) * 1000)
            self._signals.fileDone.emit(self._entry.file_id, took)
        except Exception as e:  # pragma: no cover - ultimate safety net
            self._signals.fileFailed.emit(self._entry.file_id, repr(e))


class CopyEngine(QObject):
    """Schedules copy tasks for a batch of FileEntry objects.

    Public surface used by GUI and tests:
      - submit(entries)  → enqueue
      - start()          → begin scheduling
      - pause() / resume()
      - set_concurrency(n)
      - shutdown(wait=True)
      - wait_for_idle(timeout_ms) → re-entrancy-free polling helper for tests
      - active_count(), in_flight_ids(), peak_active(), status_by_file_id()
    """

    def __init__(self, dst_root: str, *, signals: _Signals):
        super().__init__()
        self._dst_root = dst_root
        self._signals = signals
        self._pool = QThreadPool.globalInstance()
        self._pending: list[FileEntry] = []
        self._in_flight: dict[int, FileEntry] = {}
        self._status: dict[int, str] = {}
        self._paused = False
        self._stopped = False
        self._concurrency = max(1, self._pool.maxThreadCount())
        self._peak_active = 0
        self._ignore_mtime = False
        self._verify_after_copy = False
        self._verify_retries: dict[int, int] = {}
        self._dispatched_modes: dict[int, CopyMode] = {}
        signals.fileDone.connect(self._on_done, Qt.DirectConnection)
        signals.fileFailed.connect(self._on_failed, Qt.DirectConnection)

    # ----- configuration -----

    def set_concurrency(self, n: int) -> None:
        self._concurrency = max(1, n)
        self._pool.setMaxThreadCount(self._concurrency)
        self._maybe_schedule_more()

    def set_ignore_mtime(self, on: bool) -> None:
        self._ignore_mtime = on

    def set_verify_after_copy(self, on: bool) -> None:
        self._verify_after_copy = on

    # ----- lifecycle -----

    def submit(self, entries: list[FileEntry]) -> None:
        for e in entries:
            self._pending.append(e)
            self._status[e.file_id] = "pending"

    def start(self) -> None:
        self._stopped = False
        self._schedule_initial()

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False
        self._maybe_schedule_more()

    def shutdown(self, *, wait: bool = True) -> None:
        self._stopped = True
        self._pool.waitForDone(60_000 if wait else 0)

    def wait_for_idle(self, *, timeout: int = 30_000) -> bool:
        deadline = time.monotonic() + timeout / 1000
        while time.monotonic() < deadline:
            if not self._pending and not self._in_flight:
                return True
            time.sleep(0.05)
        return False

    # ----- introspection -----

    def active_count(self) -> int:
        return len(self._in_flight)

    def in_flight_ids(self) -> list[int]:
        return list(self._in_flight.keys())

    def peak_active(self) -> int:
        return self._peak_active

    def status_by_file_id(self) -> dict[int, str]:
        return dict(self._status)

    # ----- internals -----

    def _schedule_initial(self) -> None:
        # Determine copy modes for each entry up-front (cheap, no IO for sizes).
        self._dispatched_modes = {}
        new_pending: list[FileEntry] = []
        for entry in self._pending:
            mode = self._classify(entry)
            self._dispatched_modes[entry.file_id] = mode
            new_pending.append(entry)
        self._pending = new_pending
        self._maybe_schedule_more()

    def _classify(self, entry: FileEntry) -> CopyMode:
        src_exists = True
        src_size = os.path.getsize(entry.src_path)
        src_mtime = os.path.getmtime(entry.src_path)
        dst_exists = os.path.exists(entry.dst_path)
        dst_size = os.path.getsize(entry.dst_path) if dst_exists else None
        dst_mtime = os.path.getmtime(entry.dst_path) if dst_exists else None
        return decide_copy_mode(
            src_exists=src_exists, src_size=src_size, src_mtime=src_mtime,
            dst_exists=dst_exists, dst_size=dst_size, dst_mtime=dst_mtime,
            ignore_mtime=self._ignore_mtime,
        )

    def _maybe_schedule_more(self) -> None:
        if self._stopped or self._paused:
            return
        while len(self._in_flight) < self._concurrency and self._pending:
            entry = self._pending.pop(0)
            mode = self._dispatched_modes.pop(entry.file_id)
            self._in_flight[entry.file_id] = entry
            self._peak_active = max(self._peak_active, len(self._in_flight))
            if self._status.get(entry.file_id) != "verifying":
                self._status[entry.file_id] = "copying"
            task = CopyTask(entry, mode, signals=self._signals)
            self._pool.start(task)

    def _on_done(self, file_id: int, took_ms: int) -> None:
        entry = self._in_flight.get(file_id)
        if entry is None:
            return

        if self._verify_after_copy:
            try:
                if compute_hash(entry.src_path) != compute_hash(entry.dst_path):
                    self._verify_retries[file_id] = self._verify_retries.get(file_id, 0) + 1
                    if self._verify_retries[file_id] > 1:
                        # Already retried once; give up.
                        self._status[file_id] = "failed"
                        self._in_flight.pop(file_id, None)
                        self._verify_retries.pop(file_id, None)
                        self._maybe_schedule_more()
                        return
                    self._status[file_id] = "verifying"
                    # Re-queue with OVERWRITE so the re-copy actually writes.
                    self._dispatched_modes[file_id] = CopyMode.OVERWRITE
                    self._pending.insert(0, entry)
                    self._maybe_schedule_more()
                    return
            except (OSError, IOError):
                self._status[file_id] = "failed"
                self._in_flight.pop(file_id, None)
                self._verify_retries.pop(file_id, None)
                self._maybe_schedule_more()
                return
        self._in_flight.pop(file_id, None)
        self._status[file_id] = "done"
        self._verify_retries.pop(file_id, None)
        self._maybe_schedule_more()

    def _on_failed(self, file_id: int, error: str) -> None:
        self._in_flight.pop(file_id, None)
        self._status[file_id] = "failed"
        self._maybe_schedule_more()


from PySide6.QtWidgets import (  # noqa: E402
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
    QSpinBox, QCheckBox, QProgressBar, QTableWidget, QTableWidgetItem,
    QHeaderView, QPlainTextEdit, QFileDialog, QMessageBox,
)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Fast File Copy")

        self._signals = _Signals()
        self._engine: CopyEngine | None = None
        self._entries_by_row: dict[int, FileEntry] = {}

        # Widgets
        self.src_edit = QLineEdit(); self.src_edit.setPlaceholderText("Source folder")
        self.dst_edit = QLineEdit(); self.dst_edit.setPlaceholderText("Destination folder")
        self.src_btn = QPushButton("Browse…")
        self.dst_btn = QPushButton("Browse…")
        self.workers = QSpinBox(); self.workers.setRange(1, 32)
        self.workers.setValue(4)
        self.ignore_mtime = QCheckBox("Ignore mtime (size-only resume)")
        self.verify_cb = QCheckBox("Verify after copy (SHA-256)")
        self.start_btn = QPushButton("Start")
        self.pause_btn = QPushButton("Pause"); self.pause_btn.setEnabled(False)
        self.resume_btn = QPushButton("Resume"); self.resume_btn.setEnabled(False)

        self.overall = QProgressBar()
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["File", "Size", "Status", "Progress", "Speed"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True)

        # Layout
        root = QWidget(); self.setCentralWidget(root)
        v = QVBoxLayout(root)

        row1 = QHBoxLayout(); row1.addWidget(self.src_edit); row1.addWidget(self.src_btn)
        row2 = QHBoxLayout(); row2.addWidget(self.dst_edit); row2.addWidget(self.dst_btn)
        row3 = QHBoxLayout(); row3.addWidget(self.workers); row3.addWidget(self.ignore_mtime)
        row3.addWidget(self.verify_cb)
        v.addLayout(row1); v.addLayout(row2); v.addLayout(row3)

        v.addWidget(self.overall)
        v.addWidget(self.table)

        actions = QHBoxLayout()
        actions.addWidget(self.start_btn); actions.addWidget(self.pause_btn)
        actions.addWidget(self.resume_btn)
        v.addLayout(actions)

        v.addWidget(self.log)

        # Wire
        self.src_btn.clicked.connect(self._pick_src)
        self.dst_btn.clicked.connect(self._pick_dst)
        self.start_btn.clicked.connect(self.start)
        self.pause_btn.clicked.connect(self._on_pause)
        self.resume_btn.clicked.connect(self._on_resume)

        self._signals.fileProgress.connect(self._on_progress)
        self._signals.fileDone.connect(self._on_done)
        self._signals.fileFailed.connect(self._on_failed)

    # Public API used by tests
    def set_src(self, path: str) -> None: self.src_edit.setText(path)
    def set_dst(self, path: str) -> None: self.dst_edit.setText(path)
    def set_concurrency(self, n: int) -> None: self.workers.setValue(n)
    def engine(self) -> CopyEngine: return self._engine  # type: ignore[return-value]

    def wait_until_done(self, *, timeout: int = 30_000) -> bool:
        if not self._engine:
            return False
        return self._engine.wait_for_idle(timeout=timeout)

    def shutdown_and_close(self) -> None:
        if self._engine:
            self._engine.shutdown(wait=True)
        self.close()

    # Slots
    def _pick_src(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Source folder")
        if d: self.src_edit.setText(d)

    def _pick_dst(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Destination folder")
        if d: self.dst_edit.setText(d)

    def start(self) -> None:
        src = self.src_edit.text().strip()
        dst = self.dst_edit.text().strip()
        if not src or not dst:
            QMessageBox.warning(self, "Missing", "Please pick source and destination.")
            return
        os.makedirs(dst, exist_ok=True)
        # Inline scan on GUI thread (designed for v1; see spec §10 risks)
        entries, _ = scan_folder(src, dst, start_id=0)
        self._entries_by_row = {i: e for i, e in enumerate(entries)}
        for e in entries:
            self._append_row(e)
        if not entries:
            QMessageBox.information(self, "Empty", "Source contained no files.")
            return
        self.overall.setMaximum(sum(e.size for e in entries))
        self.overall.setValue(0)

        self._engine = CopyEngine(dst_root=dst, signals=self._signals)
        self._engine.set_concurrency(self.workers.value())
        self._engine.set_ignore_mtime(self.ignore_mtime.isChecked())
        self._engine.set_verify_after_copy(self.verify_cb.isChecked())
        self._engine.submit(entries)
        self._engine.start()

        self.start_btn.setEnabled(False)
        self.pause_btn.setEnabled(True)
        self._log(f"Started: {len(entries)} files, {self.workers.value()} workers.")

    def _on_pause(self) -> None:
        if self._engine:
            self._engine.pause()
            self.pause_btn.setEnabled(False); self.resume_btn.setEnabled(True)
            self._log("Paused.")

    def _on_resume(self) -> None:
        if self._engine:
            self._engine.resume()
            self.pause_btn.setEnabled(True); self.resume_btn.setEnabled(False)
            self._log("Resumed.")

    def _append_row(self, e: FileEntry) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(os.path.basename(e.src_path)))
        self.table.setItem(row, 1, QTableWidgetItem(_human_size(e.size)))
        self.table.setItem(row, 2, QTableWidgetItem("pending"))
        bar = QProgressBar(); bar.setMaximum(e.size if e.size > 0 else 1); bar.setValue(0)
        self.table.setCellWidget(row, 3, bar)
        self.table.setItem(row, 4, QTableWidgetItem(""))

    def _on_progress(self, file_id: int, b: int) -> None:
        row = file_id  # entries were assigned file_id == row, monotonically
        if row >= self.table.rowCount():
            return
        bar = self.table.cellWidget(row, 3)
        if bar:
            bar.setValue(b)

    def _on_done(self, file_id: int, took_ms: int) -> None:
        row = file_id
        if row >= self.table.rowCount():
            return
        self.table.item(row, 2).setText("done")
        bar = self.table.cellWidget(row, 3)
        if bar:
            bar.setValue(bar.maximum())
        # Increment overall progress by the file's planned size.
        entry = self._entries_by_row.get(row)
        if entry is not None:
            new_val = self.overall.value() + entry.size
            self.overall.setValue(min(new_val, self.overall.maximum()))
        speed = ""
        if entry is not None and took_ms > 0:
            mb_s = entry.size / (took_ms / 1000) / (1024 * 1024)
            speed = f"{mb_s:.1f} MB/s"
        self.table.item(row, 4).setText(speed)

    def _on_failed(self, file_id: int, err: str) -> None:
        row = file_id
        if row >= self.table.rowCount():
            return
        self.table.item(row, 2).setText("failed")
        self.table.item(row, 2).setForeground(Qt.red)
        self._log(f"FAILED {file_id}: {err}")

    def _log(self, msg: str) -> None:
        self.log.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {msg}")


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


import argparse  # noqa: E402
import sys  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fast batch file copier")
    parser.add_argument("--src", help="Source folder")
    parser.add_argument("--dst", help="Destination folder")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)

    win = MainWindow()
    if args.src:
        win.set_src(args.src)
    if args.dst:
        win.set_dst(args.dst)
    win.set_concurrency(args.workers)
    if args.src and args.dst:
        win.start()
        # Run until done if invoked non-interactively for batch use.
        win.wait_until_done(timeout=24 * 60 * 60 * 1000)
        win.shutdown_and_close()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
