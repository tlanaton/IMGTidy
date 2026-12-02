# Changelog

## 0.5.0 — Sorting preview

- Add Sorting as the third library mode with least-suitable-first ranking, configurable subject/clothing/face preferences, adjustable review limits, green Keep and red Reject actions, J/K keyboard review, and bulk decisions.
- Reuse existing OpenCLIP and SigLIP 2 embeddings, retain content-addressed FP16 feedback examples after original files are recycled or removed from the index, and blend both classes of learned examples into future rankings.
- Keep review order stable after feedback; apply updated learning on explicit Refresh ranking. Recycle only explicitly selected, confirmed rejects through the existing guarded Recycle Bin API.
- Add local backup, restore and reset of learning data, and new rounded black IMGTidy artwork across application and installer assets.
- Add backward-compatible SQLite tables; no dependency or model changes. Dedicated person detection, calibration on real images, Windows acceptance and large-library benchmarks remain pending.

## 0.4.9 — Beta maintenance update

- Sort sidebar folders by displayed name, case-insensitively with natural numeric order.
- Remember the last selected image folder across restarts for both Add folder actions.
- Save duplicate exclusions without rerunning detection; update affected groups in the current results and retain the current page when possible.
- Remove a folder from the sidebar without deleting originals; defer thumbnail and AI-data cleanup to Forget deleted images. Re-adding before cleanup retains cached data for unchanged files after scanning.
- Add a backward-compatible folder-removal database column. No AI model or dependency changes.

## 0.4.8 — M41 distribution candidate

- Integrate the audited Electron 44.11.6 npm manifest and lockfile, remove legacy extract-zip from the declared tree.
- Require Node.js 22.12+ for developer setup and use npm ci. Align source GPU wheel targets with the installer; Windows source setup remains untested.
- Document successful M40.3.2 CUDA repair, M40.4 Python scan and M40.5 supplemental scans, their limits and the remaining distribution gates.
- Add rcedit attribution, model-use cautions and a distribution handoff. No runtime application or standalone bootstrap changes.

## 0.4.8 — M40.3

- Verify and repair selected AI engine despite stale install markers; reject silent CPU fallback during NVIDIA setup. Add AI device readout in Settings. Windows validation pending.

## 0.4.8 — M40.2

- Integrate tested Transformers and Hugging Face Hub versions; preserve exact installed PyTorch wheel versions during library resolution. Windows installer validation and new audit pending.

## 0.4.8 — release candidate, M37

- Versioned candidate for testing a genuine upgrade from 0.4.7.
- Added version consistency validation and upgrade acceptance instructions.
- No database schema, dependency version or application feature changes.

## 0.4.7 — release candidate, M36

- Image browsing, incremental indexing, AI text/image/colour search and dual-model support.
- Duplicate review, exclusion controls, Recycle Bin safeguards and three-image comparison.
- Windows installer, dependency reuse, uninstall inventory repair, long-path cleanup and optional model-cache removal.
- Native Open button and internal double-click preview; Electron sandbox and IPC checks; local API authentication and restricted cross-origin access.
- Mandatory upstream uv checksum verification and release vulnerability audit tooling.
- M36: refreshed documentation and restored original TokTidy copyright notice.

Known limitations: intermittent installer wizard restart, approximate duplicate matching, restricted SVG support, outstanding release-environment vulnerability and licence checks, and pending final clean-install/upgrade acceptance. No public stable release has been declared.

[Historical development changelog](docs/HISTORICAL_CHANGELOG.md) is retained for provenance; inherited video-era entries are not supported image features and version labels there are historical.
