# 0.4.7 to 0.4.8 Windows upgrade acceptance

Use a disposable test installation, not your working source installation. Use a separate Windows account or VM where possible: installer registration and application settings may be shared by installations under one account. Back up the test library and settings while the application is closed. Keep the previous setup executable and a backup of the test installation; an installer is not a database backup.

1. Install or reuse the previously tested 0.4.7 installer-managed copy. Record its version (`engine\install.json`), engine choice, library location, folder list, indexed counts, search model availability, Used flags, duplicate exclusions, and preferences. Use copies of images only.
2. Build 0.4.8 from a separate M37 source directory with `installer\build.bat`. Check the SHA-256 against `dist\IMGTidy-Setup-0.4.8.exe.sha256` using `Get-FileHash`. Copy the installer outside the target folder.
3. Close the application. Run 0.4.8 setup normally, selecting the existing installer-managed 0.4.7 test folder and the same CPU/GPU engine. Leave model downloads unchecked if already installed. Accept inventory refresh only if engine/resources/locales contain solely program files.
4. Verify setup completes, `engine\install.json` reports 0.4.8, the uninstall manifest exists, and Windows Apps lists version 0.4.8. The installer diagnostic label remains M34.8.1 and uninstall label M34.7 by design.
5. Launch and confirm the existing library opens without mandatory reindexing; compare folder counts, Used flags, exclusions and settings. Test text/image/colour searches, Open and internal preview, drag-and-drop, duplicate review and incremental indexing. Test offline with models already present. Compare originals to backup.
6. Close, restart and repeat key checks. Test default uninstall with copied originals; verify models, library and settings remain, and installed program dependencies are removed. Reinstall and confirm data can be reopened.
7. Record failures and session logs, and preserve backups. Do not publish stable until release gates in RELEASE_CANDIDATE.md and DEPENDENCY_AUDIT.md are reviewed.

No Windows upgrade has been performed by the development environment. Do not treat this checklist as completed evidence.
