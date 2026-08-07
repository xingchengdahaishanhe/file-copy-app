"""Cross-platform file copy application with PySide6 GUI."""
from __future__ import annotations

from dataclasses import dataclass
import enum


__all__ = ["CopyMode", "FileEntry", "decide_copy_mode", "compute_hash", "copy_one_file", "scan_folder", "CopyTask", "_Signals", "CopyEngine"]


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

    if mode is CopyMode.OVERWRITE:
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        src_f = open(src, "rb")
        dst_f = open(dst, "wb")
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
        if file_id in self._in_flight:
            entry = self._in_flight.get(file_id)
        else:
            entry = None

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


# Placeholder; UI performs a direct scan on the GUI thread for v1.
class ScanWorker:  # pragma: no cover - placeholder
    def __init__(self, *args, **kwargs):
        raise NotImplementedError("Scanner runs inline in v1; see MainWindow._scan().")
