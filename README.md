# Fast File Copy

Cross-platform GUI file-copy tool with **parallel**, **resumable**, **optionally-verified** batch copying.

## Install

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

> The PySide6 wheel bundle is approximately **430 MB**. If your network connection
> is slow or unreliable, you may want to install from an alternate pip mirror, e.g.:
>
> ```bash
> pip install -i https://pypi.tuna.tsinghua.edu.cn/simple PySide6
> ```

## Run

```bash
python copyapp.py                                  # launch GUI
python copyapp.py --src ./a --dst ./b             # pre-fill GUI
python copyapp.py --src ./a --dst ./b --workers 8 # batch mode: copy and exit
```

## Test

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Behavior

- **Parallel** — `QThreadPool` sized by the "Workers" spinbox (1–32).
- **Resume** — already-copied destination files with the same source mtime are skipped. Files with smaller destination sizes are appended to.
- **Verify (optional)** — check the box to SHA-256-verify each file after copy; mismatches trigger a fresh recopy.
- **Pause/Resume** — the in-flight tasks drain, then no new copies start until you click Resume.

## Known Limitations

See `docs/superpowers/specs/2026-08-08-file-copy-app-design.md` §10 (Open Risks).
