# Windows EXE Build via GitHub Actions — Design Spec

**Date**: 2026-08-18
**Topic**: Package the single-file PySide6 app into a Windows x64 EXE via GitHub Actions CI
**Status**: Approved

## 1. Goals & Constraints

- **Goal**: Produce a single-file `copyapp.exe` for Windows 10/11 x64 that users can download and double-click to run.
- **Build location**: GitHub Actions CI (no local Windows machine needed).
- **Tool**: PyInstaller `--onefile --windowed` (chosen over Nuitka for PySide6 maturity).
- **Packaging host**: `windows-latest` (x64) runner.
- **Constraints**:
  - PyInstaller cannot cross-compile; building must happen on a Windows runner.
  - Current dev host is macOS Apple Silicon; we only author the CI workflow here.
  - App has no config files, icons, or bundled data → clean onefile build, no `--add-data`.

## 2. Architecture

Single new file: `.github/workflows/build-windows.yml`.

```
┌───────────────────────────────┐
│ push tag v* / manual dispatch │
└──────────────┬────────────────┘
               ▼
┌───────────────────────────────┐
│ windows-latest runner         │
│ 1. checkout                   │
│ 2. setup-python 3.12 x64      │
│ 3. pip install PySide6+PyInst │
│ 4. pyinstaller --onefile ...  │
│ 5. smoke: copyapp.exe --help  │
│ 6. zip → copyapp-<ver>-win.zip│
└──────────────┬────────────────┘
               ▼
   ┌─────────────────────┐
   │ upload artifact     │  (always: build log + exe)
   │ + release (on tag)  │  (attach zip to GitHub Release)
   └─────────────────────┘
```

## 3. Workflow Contents

`.github/workflows/build-windows.yml`:

- **Triggers**:
  - `push` on tags `v*`
  - `workflow_dispatch` (manual button)
- **Job**: `build-windows`, `runs-on: windows-latest`
- **Steps**:
  1. `actions/checkout@v4`
  2. `actions/setup-python@v5` with `python-version: '3.12'`
  3. `pip install -r requirements.txt pyinstaller`
  4. `pyinstaller --onefile --windowed --name copyapp copyapp.py`
  5. Smoke: run `dist/copyapp.exe --help`, assert exit 0 (proves Qt imports + executable linkage; argparse path exits before QApplication is constructed)
  6. Compute version from tag (strip leading `v`) or `dev` when untagged
  7. `Compress-Archive` → `copyapp-<version>-windows-x64.zip` (contains `copyapp.exe`)
  8. `actions/upload-artifact@v4` → always upload the zip (tagged or not)
  9. On tag: `softprops/action-gh-release@v2` to attach the zip as a Release asset
- **Env**: `PYTHONUTF8: "1"` (safe handling of non-ASCII paths/content on Windows).

## 4. Error Handling

- **Build failure**: workflow turns red, no artifact, no release. README explains local reproduction: `pip install -r requirements.txt pyinstaller && pyinstaller --onefile --windowed --name copyapp copyapp.py` on a Windows box.
- **Qt plugin missing**: smoke step (`--help`) fails → red workflow → prevents shipping a non-running EXE.
- **Slow PySide6 download**: GitHub-hosted runners use a fast pip index; not a concern.
- **Missing tag**: untagged builds still upload the artifact; release step is skipped.

## 5. Known Limitations / Risks

| Risk | Mitigation |
|------|------------|
| PyInstaller onefile slow first launch (3–10 s temp extraction) | Documented in README; acceptable for a GUI tool |
| Antivirus false positives on onefile PyInstaller EXEs | No code signing in v1; README documents "add trust" steps |
| Large EXE (≈80–120 MB, PySide6 footprint) | Inherent to PySide6; no way around without Nuitka/embedded Python |
| Chinese paths / filenames | `PYTHONUTF8=1` env var; app uses pure-Python file APIs |
| No custom icon in v1 | `--icon` needs an `.ico`; deferred (YAGNI) |

## 6. Testing

- **Existing 25 unit tests** run on a `macos-latest` job in the same workflow as a quality gate (not a release gate). This keeps the repo healthy across platforms.
- **Windows smoke**: `dist/copyapp.exe --help` must exit 0.
- **Manual acceptance (user)**: download zip → Windows → double-click → pick source/dest folder → copy a small tree.

## 7. Deliverables

```
.github/workflows/build-windows.yml   # CI workflow (only new file)
README.md                             # add "Build Windows EXE" + "Download/Install" sections
docs/superpowers/specs/2026-08-18-windows-exe-build-design.md  # this spec
```

## 8. Out of Scope (v1)

- Code signing (needs cert) / smart-screen reputation.
- Custom `.ico` icon.
- ARM64 and x86 32-bit builds.
- Installer (NSIS/Inno Setup) / auto-update.
- Nuitka pipeline (chosen PyInstaller).