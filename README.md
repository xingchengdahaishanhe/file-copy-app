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

## Build a Windows EXE

The app is packaged into a single `copyapp.exe` for Windows 10/11 x64 via
[GitHub Actions](.github/workflows/build-windows.yml) (PyInstaller `--onefile`).

### From a release tag

```bash
git tag v1.0.0
git push origin v1.0.0
```

The workflow builds the EXE and attaches `copyapp-1.0.0-windows-x64.zip` to the
corresponding GitHub Release page.

### Manual trigger (no tag)

Open the **Actions** tab → **Build Windows EXE** → **Run workflow**. The zip is
published as a workflow artifact ("copyapp-windows-x64").

### Build locally (Windows)

```bat
pip install -r requirements.txt pyinstaller
pyinstaller --onefile --windowed --name copyapp copyapp.py
```

## Download & Install

1. Download `copyapp-*-windows-x64.zip` from the Release page (or workflow artifacts).
2. Right-click the zip → **Extract All** → open the folder → double-click `copyapp.exe`.
3. No installation required; the EXE is fully self-contained.

> **First launch** may take 3–10 seconds while the one-file executable unpacks to a
> temp folder. If SmartScreen warns, click **More info → Run anyway**; this is a
> common false positive for PyInstaller-built EXEs (no code-signing certificate yet).

## Known Limitations

See `docs/superpowers/specs/2026-08-08-file-copy-app-design.md` §10 (Open Risks).
