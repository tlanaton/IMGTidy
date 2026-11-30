# IMGTidy M27 — installer-source release candidate

This archive is a source distribution, not a compiled or signed installer. Existing source installations should continue to use the source update workflow. Do not install the setup executable over a source checkout.

## Build on Windows
1. Extract the source to a separate build directory.
2. Install NSIS 3 with AMD64 Unicode target support (https://nsis.sourceforge.io/).
3. Open a command prompt in `installer` and run `build.bat`. The script downloads and verifies rcedit and builds `dist\IMGTidy-Setup-0.4.7.exe`.
4. Test on a disposable Windows 10/11 x64 account or VM before using a production library. Internet is required for runtime/dependency downloads. The executable is unsigned.

## Acceptance checklist (not yet performed)
- Fresh install on a non-system drive; test CPU and NVIDIA choices separately.
- Confirm optional model download can be skipped; index a small copied test library, then search offline after model downloads.
- Check native drag to Explorer and Resolve, comparison, decoder installation, preferences and cache paths.
- Close app, rerun setup in the same installer-managed folder; check existing data, settings, Used flags and duplicate exclusions survive.
- Interrupt a download and rerun setup; check recovery and error reporting.
- Uninstall: check shortcuts/registration and launcher are removed; confirm originals, library, settings, model files and runtime dependencies remain. This deliberately conservative uninstaller does not reclaim most disk space. Do not manually delete retained directories without checking their contents and library paths.
- Reinstall and verify library can be reopened.

## Changes
- Installer refuses ordinary nonempty destinations unless an installer bootstrap or installation record exists.
- Removes the inherited library/settings deletion sections and recursive program-tree removal from uninstall.
- Stops deleting the Chromium third-party notice during runtime installation.
- Checks image-server and essential library imports before recording successful installation; records the chosen CPU/GPU engine.
- Sets shortcut working directories to the installation root.

## Verified here
25 existing Python backend tests passed on Linux. Windows NSIS compilation, PowerShell execution, actual downloads, GPU and upgrade/uninstall flows remain unverified. No claim of a ready-to-distribute installer is made. Full third-party licence and signing review remains necessary.

## M29 repeatable build procedure
From a clean source directory, run `installer\build.bat` (or `powershell -NoProfile -ExecutionPolicy Bypass -File installer\build-release.ps1`). The build script verifies the existing pinned rcedit hash, removes stale output for this version, records NSIS output and generates a SHA-256 checksum. An explicit NSIS executable can be supplied via `-MakeNsis`. Build in a separate directory, never in the live installation.

Alternatively, commit the source including `.github/workflows/windows-installer.yml` to a GitHub repository. In Actions, choose **Windows installer candidate**, then **Run workflow**. Download the resulting artifact after a successful run. The workflow uses Windows Server 2022 and NSIS 3.11. It does not publish a release or sign the executable. Neither the workflow nor the PowerShell build script was executed in the Linux development environment. A repeatable procedure is not a guarantee of bit-identical builds: several installation-time dependencies remain version ranges.

Verify the downloaded executable with `Get-FileHash -Algorithm SHA256 .\IMGTidy-Setup-0.4.7.exe` and compare the value with the accompanying `.sha256` file. A checksum does not establish publisher authenticity. Run the above acceptance checklist before distributing the unsigned installer.

To reproduce the large-library test from a configured source installation, run from the project root in PowerShell:

```powershell
$env:PYTHONPATH = 'backend'
$env:OPENBLAS_NUM_THREADS = '1'
.\.venv\Scripts\python.exe tools\benchmark-duplicates.py --count 500000 --dim 512
```

This uses a disposable synthetic database, not your library. It may require substantial RAM and disk space. The script reports per-mode elapsed time, planted pair recall, whether candidate buckets were capped, and RSS measured after each operation (not peak memory). Synthetic recall is not a guarantee of accuracy for real images.

## M31 dependency review
See DEPENDENCY_AUDIT.md for the release-environment inventory procedure. M31 does not change the installer or dependency versions.
