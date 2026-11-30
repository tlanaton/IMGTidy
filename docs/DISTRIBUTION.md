# Distribution handoff — IMGTidy 0.4.8

Recommended first distribution: a clearly labelled **pre-release** on GitHub, not a stable release. This source candidate is not a compiled or signed installer. Do not publish until the gates below are addressed or documented and accepted by the maintainer.

## 1. Final acceptance (Windows)

- [ ] Build from this exact source in a separate folder using `installer\build.bat` (NSIS 3 Unicode; Windows x64). Keep the build log privately.
- [ ] Install on a clean disposable Windows account or VM in CPU mode, and on NVIDIA hardware in GPU mode. Confirm downloads, first launch, device diagnostics, both models' text and image search, indexing, duplicates and native drag/open. Check SigLIP 2 CUDA specifically; OpenCLIP CUDA was confirmed on M40.3.2.
- [ ] Test upgrading a disposable older installation, including settings, Used flags, embeddings, exclusions, offline search and thumbnail cache. Test interrupted setup/retry and uninstall/reinstall without losing originals or library. Review any recurrence of the installer restart.
- [ ] Run the developer workflow on a supported Node LTS (22.12 minimum, 24 recommended), verify `npm ci` and Electron launch, and run the Windows CI workflow. Source GPU setup has changed and needs testing independently.
- [ ] Audit exact final CPU and GPU environments, optional decoders, installed Electron/Chromium and native DLLs. Retain private evidence. Current reports cover one GPU environment and candidate npm tree only.
- [ ] Review upstream notices, inherited assets, native CUDA/decoder licence obligations, model intended-use limitations and domain-specific suitability. Obtain missing exact-version notices and decide whether OpenCLIP should be offered in the public release. Do not bundle weights or mirror third-party wheels without a separate review.
- [ ] Decide whether to sign. If signing, sign the finished installer before computing the final SHA-256. Otherwise disclose unsigned status prominently; do not instruct users to disable security protections. Consider antivirus vendor false-positive submission only for the final artifact.

## 2. Repository and release assets

Create a clean repository from the extracted source files (including `.github` and `.gitignore`). Review tracked files before pushing: never publish personal libraries, models, local databases, credentials, private logs, audit reports containing local paths or temporary environments. `.gitignore` is a guardrail, not a complete privacy filter. Keep the upstream MIT attribution and consider a fork or link to TokTidy. Verify rights to inherited artwork.

After the acceptance checks, create a GitHub draft release with tag `v0.4.8-beta.1` and title `IMGTidy 0.4.8 — public beta`. Mark it as a pre-release. The application version remains 0.4.8; the tag indicates release status. Use the release-note draft in `PUBLIC_RELEASE_NOTES.md` and edit it to reflect the actual final test results and signing decision.

Attach the locally built `IMGTidy-Setup-0.4.8.exe` and its matching `IMGTidy-Setup-0.4.8.exe.sha256`. Attach the third-party notices and any additional required notices for the final payload. GitHub automatically provides source archives from the tagged commit. Do not upload private build logs. Do not call an unbuilt ZIP a Windows installer.

Run `python tools/verify-release-artifact.py dist/IMGTidy-Setup-0.4.8.exe` against the actual final files (regenerate sidecar after signing if applicable). Download the draft release assets for an independent final check if available. Verify that the repository points to the exact source commit used to build the installer.

## 3. After publication

Enable private vulnerability reporting on the repository if available; review issues and update dependencies as new advisories emerge. Keep the previous working candidate available for rollback. Publish release checksums and explain the initial online setup and subsequent offline inference. Do not claim a zero-risk application based on a package scan. Never require antivirus to be disabled.

## M42 — Stage the actual release files

1. Build on Windows as above. Keep the build log private. Complete the acceptance record in `docs/FINAL_ACCEPTANCE.md`.
2. If signing, use your own trusted code-signing provider and timestamping service; verify the signature on Windows and regenerate the checksum after signing. In PowerShell from the source root: `$p = Get-Item 'dist/IMGTidy-Setup-0.4.8.exe'; $h = (Get-FileHash -LiteralPath $p.FullName -Algorithm SHA256).Hash.ToLowerInvariant(); "$h  $($p.Name)" | Set-Content -LiteralPath ($p.FullName + '.sha256') -Encoding ascii`. If unsigned, retain the original checksum and disclose that status.
3. With Python 3.11+ available on PATH, double-click `tools/prepare-public-release.bat`. The tool verifies the checksum and copies only the installer, checksum, MIT licence and third-party notice summary into a new `dist/public-beta-assets` directory. It refuses an existing output directory; archive old output separately rather than mix builds. This is staging, not a release gate or proof of signature validity. Add any required exact-version notices after review.
4. In your GitHub account create a repository named IMGTidy (private initially). With GitHub Desktop, choose File > Add local repository, select the extracted source root, and create a repository there if prompted. Review every tracked file before committing and publishing to the private repository. Do not upload the entire working installation. Keep the commit used for the installer build recorded.
5. In the repository on GitHub choose Releases > Draft a new release. Create tag `v0.4.8-beta.1` targeting that exact commit, enter the beta title and adapted public release notes, and attach only the reviewed staged assets. Select pre-release and save as draft. Review the draft and all remaining gates before publishing or making the repository public. GitHub supplies source archives automatically.
