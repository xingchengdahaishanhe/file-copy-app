# Windows EXE Build Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a GitHub Actions workflow that builds `copyapp.py` into a single-file Windows x64 `copyapp.exe` and attaches it to GitHub Releases.

**Architecture:** One workflow file with two jobs. A `tests` job (macOS runner) runs the existing 25 pytest tests as a quality gate. A `build-windows` job (Windows runner) installs PySide6 + PyInstaller, builds `--onefile --windowed`, smoke-tests `copyapp.exe --help`, zips the EXE as `copyapp-<ver>-windows-x64.zip`, uploads it as a workflow artifact, and (on a `v*` tag) attaches it to a GitHub Release.

**Tech Stack:** GitHub Actions, `windows-latest` + `macos-latest` runners, Python 3.12, PyInstaller, PowerShell (`Compress-Archive`).

---

## File Structure

```
.github/workflows/build-windows.yml   # create — CI workflow (the core deliverable)
README.md                             # modify — add "Build Windows EXE" + "Download & Install" sections
docs/superpowers/specs/2026-08-18-windows-exe-build-design.md  # (already committed)
```

No application code changes are required — `copyapp.py` is already Windows-compatible (pure `os`/`pathlib` APIs, PySide6).

---

## Task 1: Create the GitHub Actions Workflow

**Files:**
- Create: `.github/workflows/build-windows.yml`

- [ ] **Step 1: Create the workflow file**

`.github/workflows/build-windows.yml`:

```yaml
name: Build Windows EXE

on:
  push:
    tags:
      - 'v*'
  workflow_dispatch:

env:
  PYTHONUTF8: "1"

jobs:
  tests:
    name: Run test suite (quality gate)
    runs-on: macos-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - name: Install dependencies
        run: pip install -r requirements-dev.txt
      - name: Run pytest
        run: pytest -q

  build-windows:
    name: Build copyapp.exe (Windows x64)
    runs-on: windows-latest
    needs: tests
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
          architecture: 'x64'

      - name: Install build deps
        run: pip install -r requirements.txt pyinstaller

      - name: Build EXE with PyInstaller
        run: pyinstaller --onefile --windowed --name copyapp copyapp.py

      - name: Smoke test (headless CLI)
        shell: pwsh
        run: |
          $output = & .\dist\copyapp.exe --help 2>&1
          if ($LASTEXITCODE -ne 0) { throw "copyapp.exe --help exited with $LASTEXITCODE" }
          Write-Host "Smoke OK:"
          Write-Host $output

      - name: Compute version
        id: version
        shell: pwsh
        run: |
          $tag = "${{ github.ref_name }}"
          if ($tag -match '^v(.+)$') { $ver = $Matches[1] }
          else { $ver = 'dev' }
          "version=$ver" | Out-File -FilePath $env:GITHUB_OUTPUT -Append

      - name: Zip EXE
        shell: pwsh
        run: |
          Compress-Archive -Path .\dist\copyapp.exe -DestinationPath "copyapp-${{ steps.version.outputs.version }}-windows-x64.zip" -Force
          Get-Item "copyapp-${{ steps.version.outputs.version }}-windows-x64.zip" | Select-Object Name, Length

      - name: Upload artifact
        uses: actions/upload-artifact@v4
        with:
          name: copyapp-windows-x64
          path: copyapp-*-windows-x64.zip

      - name: Create Release (on tag only)
        if: startsWith(github.ref, 'refs/tags/v')
        uses: softprops/action-gh-release@v2
        with:
          files: copyapp-*-windows-x64.zip
          generate_release_notes: true
```

- [ ] **Step 2: Validate the workflow YAML parses**

Run (from repo root, macOS):

```bash
python3 -c "import yaml; d=yaml.safe_load(open('.github/workflows/build-windows.yml')); print('jobs:', list(d['jobs'].keys()))"
```

Expected output:
```
jobs: ['tests', 'build-windows']
```

Note: `yaml` may not be installed. If not, install it (not committed) or use a fallback:

```bash
python3 -c "print('skipped: PyYAML not available')"
```

And instead visually verify indentation matches the file above exactly (GitHub Actions YAML is sensitive to indentation; the `on:` key must be at column 1).

- [ ] **Step 3: Commit**

```bash
git add .github/workflows/build-windows.yml
git commit -m "ci: add GitHub Actions workflow to build Windows EXE via PyInstaller"
```

---

## Task 2: README — Build & Download Instructions

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Insert two new sections**

Append before the "Known Limitations" section (line 42 of current README):

```markdown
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
```

- [ ] **Step 2: Verify README renders correctly**

Read the file and confirm:
- The two new sections sit **between** "## Test" and "## Known Limitations".
- Markdown heading levels are consistent (`##` for sections).
- No duplicate "## Install" heading.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: add Windows EXE build and download instructions to README"
```

---

## Task 3: Local Cross-Check of Workflow Correctness

**Files:**
- (no file changes)

- [ ] **Step 1: Confirm `main()` supports the headless `--help` smoke path**

Read `copyapp.py` lines around `def main`. Verify `parser.parse_args(argv)` happens **before** `QApplication(...)` is created. If argparse sees `--help`, it prints usage and calls `sys.exit(0)` before any Qt widget is constructed — this is what makes `dist\copyapp.exe --help` a valid CI smoke test on a headless runner.

Confirm by running (macOS, offscreen):

```bash
QT_QPA_PLATFORM=offscreen python3 copyapp.py --help
```

Expected: usage text printed, exit code 0. (Verify with `echo $?` → `0`.)

- [ ] **Step 2: Confirm full test suite still green**

```bash
QT_QPA_PLATFORM=offscreen python3 -m pytest -q
```

Expected: `25 passed`.

- [ ] **Step 3: Commit (only if step 1 revealed a needed change; otherwise nothing to commit)**

If `--help` exits non-zero or requires Qt, fix `main()` so the argparse `--help` path exits before `QApplication`, then commit:

```bash
git add copyapp.py
git commit -m "fix: ensure --help exits before QApplication construction for headless smoke"
```

Otherwise: **no commit needed** — the workflow is validated as-is.

---

## Self-Review

**1. Spec coverage:**

| Spec § | Requirement | Task |
|--------|-------------|------|
| §3 workflow contents | triggers (tags + dispatch) | Task 1 |
| §3 steps 1–9 | checkout, setup-python, install, pyinstaller, smoke, version, zip, upload, release | Task 1 |
| §3 env PYTHONUTF8 | env var set | Task 1 |
| §4 error handling | smoke gates release; README local repro | Task 1 (smoke) + Task 2 (local repro doc) |
| §5 risks | first-launch note, AV note, no signing | Task 2 (README) |
| §6 testing | existing 25 tests on macos job | Task 1 (`tests` job) |
| §6 manual acceptance | download → run → copy | Task 2 (README steps) |
| §7 deliverables | workflow + README + spec | Tasks 1–2 |

**2. Placeholder scan:** No TBD/TODO. Every step has concrete code/commands. ✅

**3. Type consistency:** 
- `on:` key at column 1 in YAML (required). 
- `copyapp-*-windows-x64.zip` glob used consistently across zip/upload/release steps. 
- Version computed in one place (`steps.version.outputs.version`). 
- `--help` smoke relies on `main()` ordering — Task 3 verifies, not assumes. ✅

**No fixes required.** Plan is ready for execution.