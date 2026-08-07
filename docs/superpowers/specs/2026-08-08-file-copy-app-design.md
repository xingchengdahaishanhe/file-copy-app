# File Copy App — Design Spec

**Date**: 2026-08-08
**Topic**: Cross-platform GUI file-copy software focused on fast batch copying
**Status**: Approved (pending written-spec review)

## 1. Goals & Constraints

- **Form**: Desktop GUI application.
- **Platforms**: macOS, Windows, Linux.
- **Tech stack**: Python 3.10+ with PySide6 (Qt 6.6+).
- **Distribution**: Single-file `copyapp.py` plus `requirements.txt`.
- **Core capability priorities**: parallel copying, file-level resume, optional integrity verification, progress visualization with pause/resume.
- **Out of scope (YAGNI)**: network protocols (S3, FTP, SMB), scheduled jobs, task-level persistence, file renaming/transformation.

## 2. Architecture

Everything runs in a single OS process. Qt's event loop coordinates the GUI thread, a dedicated scanner thread, and a `QThreadPool` of worker threads.

```
┌──────────────────────────┐
│ MainWindow  (GUI thread) │
└──────────┬───────────────┘
           │ signals
           ▼
┌──────────────────────────┐     schedule file tasks
│ CopyEngine               │◀──────────────────┐
│  - QThreadPool           │                   │
│  - pending queue         │                   │
│  - concurrency limiter   │                   │
└──────────┬───────────────┘                   │
           │ QThreadPool.start(CopyTask)      │
           ▼                                   │
┌──────────────────────────┐                   │
│ CopyTask  (worker thread)│── fileDone ───────┘
│  - file copy w/ resume   │
│  - chunked 1 MiB         │
│  - per-file signals      │
└──────────────────────────┘

┌──────────────────────────┐
│ ScanWorker  (QThread)    │── fileFound → MainWindow (lists)
└──────────────────────────┘
```

**Per-file state machine**: `pending → copying → verifying → {done | failed | skipped}`

**Signal names**:
- `fileFound(FileEntry)` — scanner → MainWindow (row insert)
- `fileProgress(file_id, bytes_copied)` — CopyTask → MainWindow (row update)
- `fileDone(file_id, took_ms, status)` — CopyTask → MainWindow + CopyEngine
- `fileFailed(file_id, error_msg)` — CopyTask → MainWindow (row error)
- `scanFinished()` — ScanWorker → CopyEngine (begin scheduling)

## 3. Components

All components live in a single `copyapp.py`.

### 3.1 FileEntry
Plain dataclass: `src_path, dst_path, size, mtime, status`. Carried via signals; cheap and inspectable.

### 3.2 ScanWorker (QObject, moved to QThread)
- Walks the source folder with `os.walk`.
- Emits `fileFound` per file with computed destination path under the target root (mirrors the relative path).
- Supports cancellation via a `threading.Event` checked periodically.
- Emits `scanFinished()` at end.

### 3.3 CopyTask (QRunnable)
- Copies one source file to its destination.
- The engine first consults the **§4 decision table** and passes a `CopyMode` to the task (`SKIP | APPEND | OVERWRITE`). The task does not duplicate that policy.
- Algorithm once the mode is known:
  1. `SKIP`: emit `fileDone(..., status='skipped')`, return. No `open()` calls on either file.
  2. `APPEND`: open src `"rb"`, dst `"r+b"`, seek dst to end, then chunk loop.
  3. `OVERWRITE`: open src `"rb"`, dst `"wb"` (creating parents as needed), then chunk loop from offset 0.
  4. Chunk loop: read 1 MiB, write, accumulate `bytes_done`. Emit `fileProgress` once per 16 MiB of accumulated writes to keep signal traffic low.
  5. On EOF: close both files, emit `fileDone(..., status='done')`.
  6. On any `OSError`/`IOError`: emit `fileFailed`. Do **not** retry.
- If verification is enabled (engine flag), after `fileDone` the task re-opens the dst and computes SHA-256; if it differs from the source hash, the engine re-queues the file with `OVERWRITE`.

### 3.4 CopyEngine (QObject)
- Owns the `QThreadPool` and a list of `FileEntry`.
- On `scanFinished`: starts scheduling.
- Schedules by listening to `fileDone` and submitting the next pending entry whenever the pool has free slots.
- Public API: `setConcurrency(int)`, `pause()`, `resume()`, `shutdown(wait=True)`.

### 3.5 MainWindow (QMainWindow)
- Source folder picker (line edit + Browse button).
- Target folder picker.
- Concurrency spinbox (1–32, default = CPU count).
- Checkbox: "Verify after copy (SHA-256)".
- Start / Pause / Resume buttons.
- File table columns: `filename, size, status, progress bar, speed, ETA`.
- Overall progress bar (bytes_done / total_bytes).
- Log panel (errors, warnings).

### 3.6 main()
- Optional CLI: `python copyapp.py [--src PATH] [--dst PATH] [--workers N]` pre-fills the GUI; the GUI still drives execution (no headless mode in v1).

## 4. Resume / Reuse Logic

Deterministic per-file decision table when dst already exists:

| Source mtime vs dst mtime | dst.size vs src.size | Action                              |
|---------------------------|----------------------|-------------------------------------|
| Source newer              | any                  | Delete dst, recopy from start       |
| Equal                     | `dst == src`         | Mark `skipped` (no I/O)             |
| Equal                     | `0 < dst < src`      | Append from `dst.size` (resume)     |
| Equal                     | `dst > src`          | Delete dst, recopy from start       |
| Equal                     | dst missing          | Create dst, copy from start         |

A checkbox **"Ignore mtime (size-only)"** forces the engine to skip the mtime row and rely on size comparisons only (useful for cross-machine copies).

## 5. Error Handling

- **Per-file failure**: never blocks the rest of the batch. Failed row is highlighted red with the error message in the log panel.
- **Disk full (`ENOSPC`)**: engine stops scheduling new tasks, completes in-flight tasks gracefully, pops an error dialog, sets overall status to "Stopped".
- **Permission denied**: treated as per-file failure.
- **Pause/Resume**:
  - `pause()` stops pulling new `pending` entries into the pool. In-flight tasks run to completion of their current file.
  - `resume()` resumes scheduling.
  - Window close during a copy prompts a confirmation; on confirm the engine calls `shutdown(wait=True)`.
- **Crash recovery**: not persisted at the task level in v1. On relaunch, partially copied dst files are detected by the resume rule (size < src.size) and appended normally.

## 6. Integrity Verification (Optional)

- Default: **off**.
- When on: after each `fileDone`, the task computes SHA-256 over src and dst and compares. Mismatch triggers a fresh full recopy (does not use the resume path).
- Logged per file with duration overhead.

## 7. Testing

`tests/` directory, runnable via `pytest -q`.

### 7.1 Unit tests (`test_copy_engine.py`)
1. **Fresh copy** — 5 MiB random source → run engine → dst exists, size matches, sha256 matches.
2. **Resume** — pre-create dst with 2.5 MiB of correct prefix and zero pad the rest → run engine → engine finishes in <60% of fresh-copy time; final sha256 matches; speed-up asserted.
3. **Skip complete** — pre-create dst matching size → engine emits `skipped` and performs **zero** `open()` calls on src (mock verified).
4. **Failure isolation** — one dst path is a read-only file (raises `PermissionError`); rest of the 10-file batch still completes.
5. **Concurrency limit** — 20 × 1 MiB files, `setConcurrency(4)` → peak `QThreadPool.activeThreadCount()` ≤ 4 (mock).
6. **Pause/resume** — start, `pause()` immediately, wait for in-flight tasks to drain, assert that during the paused window **no `pending` entry transitions to `copying`** (using a captured snapshot of the engine's pending list), then `resume()` and assert all entries reach a terminal state.

### 7.2 Verification tests (`test_integrity.py`)
- Mutate dst mid-copy (simulate mtime change) → engine detects, deletes, recopies.
- Hash mismatch detected → fresh recopy.

### 7.3 GUI smoke (`test_smoke_gui.py`)
- Uses `pytest-qt`'s `qtbot`; sets `QT_QPA_PLATFORM=offscreen` for CI.
- Boots `MainWindow`, triggers Start on a tempdir fixture, asserts ≥ 1 row reaches `done` within 5 s without exceptions.

### 7.4 Dependency manifests
- `requirements.txt`: `PySide6>=6.6`.
- `requirements-dev.txt`: `-r requirements.txt`, `pytest>=8`, `pytest-qt>=4`.

### 7.5 Manual smoke (out of CI)
```
python copyapp.py --src ./test_data/src --dst ./test_data/dst --workers 4
```
Expectation: UI responsive; on a single SSD with 4 workers, sustained throughput ≥ 400 MB/s on a 1 GB payload mix.

## 8. Deliverables

```
文件拷贝/
├── copyapp.py              # single-file app (≈600 lines)
├── requirements.txt
├── requirements-dev.txt
├── README.md               # usage + screenshot notes
├── docs/superpowers/specs/ # design docs
└── tests/                  # pytest suite
    ├── test_copy_engine.py
    ├── test_integrity.py
    └── test_smoke_gui.py
```

## 9. Out of Scope (v1)

- Cloud / network sources.
- Scheduled or cron-style jobs.
- Crash-resilient task persistence beyond file-level resume.
- File renaming, in-place conversion, compression.
- Cross-volume moves (copy + delete source).
- Localization (UI strings are English-only; Python source).
- Installer / signed builds.

## 10. Open Risks

- **Python I/O throughput ceiling**: large-block `open/read/write` is single-threaded per file; concurrent files compensate but a single >100 GiB file cannot exceed Python's per-thread cap. Mitigation: optional `os.copy_file_range` / `sendfile` for Linux/macOS could be added later.
- **Headless Windows runner** requires GUI testing via `xvfb` or `offscreen`; documented but not enforced in v1.
- **Hash verification doubles read traffic** on opt-in; documented in UI.
