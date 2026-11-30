## IMGTidy 0.7.4 (storage controls)
- Added Move and “I moved it myself” controls beside all four image-storage entries. The current storage format keeps the database, thumbnails and embedding table together, so these controls move/relink the coordinated library bundle to avoid breaking references.
- New image libraries default to an `IMGTidy Data\Image Library` folder beside the application installation, including portable installs on non-C: drives. Existing explicitly configured libraries are preserved.
- Removed the obsolete video “Failed clips” section from the image-mode Library & cache settings; Failed images remains the relevant report.

# Changelog

## 0.4.5
- Fixed speech transcription failing with "TypeError: open() got an unexpected keyword argument 'metadata_errors'" on new installs. IMGTidy now decodes audio with its own ffmpeg instead of relying on faster-whisper's PyAV decoder, and PyAV is pinned to a version faster-whisper supports.
- Clips that failed this way can be fixed with Settings > Library & cache > Retry failed clips, then "Index new clips". Nothing is re-decoded; only the transcription step runs again.

## 0.4.4
- The installed IMGTidy folder can now be moved: the engine no longer depends on paths from the original location, and IMGTidy updates its shortcuts and its "Installed apps" entry the next time it opens.
- Running the installer again repairs a moved installation without downloading the libraries again.

## 0.4.3
- Fixed AI model downloads failing on some Windows PCs with "WinError 1314" (symbolic links). Models are now always stored as normal files. A download that failed this way is finished on the next attempt without downloading again.

## 0.4.2
- Removed the "Open the guide" link from the installer's last page.
- Clearer first-run wizard text; the cache can go straight into a folder named like "IMGTidy Cache".
- The "can't find its cache" screen no longer shows command-line hints.

## 0.4.1
- Installer: the final "measuring installed size" step no longer fills the details list with thousands of lines.

## 0.4.0
- New name: **IMGTidy**.
- New Windows installer: step-by-step setup that downloads everything, GPU or CPU-only engine, optional desktop shortcut, launch at the end, and a proper uninstaller (listed in Windows "Installed apps").

## 0.3.0
- TikTok-style colour theme and new icon.
- "Trio" is now "Splitscreen View"; "Image" is now "Search by Image".
- New colour picker with an Apply button; starts on white.
- "Both models" search (merged rankings) and multi-phrasing search; OpenCLIP is the default.
- IMGTidy.exe launcher for source installs; the Desktop shortcut repairs itself after the folder moves.

## 0.2.0
- Desktop app: previews grid, search, drag to Premiere, trio, settings, diagnostics.

## 0.1.0
- Indexer, search and command line.

## Image backend milestone 2

- Added authenticated local HTTP endpoints for image-folder management, recursive
  scans, serial background indexing, image pagination, and cached-thumbnail delivery.
- Added image-library state and indexing progress endpoints.
- The image database and thumbnail cache live in `%APPDATA%\\IMGTidy\\image-library`,
  separate from the existing video library/cache.
- Image indexing runs one source image at a time, yields between files, and temporarily
  lowers process priority where supported; it restores the prior priority afterwards.
- Failed image decodes remain retryable on a later indexing run.
- Added an HTTP API smoke test; all three backend tests pass.

## IMGTidy image workspace milestone 3
- Added a dedicated Images workspace alongside the legacy video workspace.
- Added image-folder onboarding, scanning, background indexing controls, paginated thumbnail grid, filename filtering, folder filtering, selection, and full-resolution viewer.
- Added authenticated read-only original-image streaming with folder-boundary path validation.
- Limited thumbnail request concurrency to six workers for gentler loading.
- Corrected renderer API authentication header and Python module launch names to use the existing `toktidy` package.
- Reworked first-run folder/index steps to use the isolated image library.

## Milestone 4 — comparison and safe image removal

- Added a three-slot still-image comparison overlay for two or three selected images.
- Comparison supports independent wheel zoom, drag-to-pan, and fit/reset.
- Added Ctrl/Cmd multi-select, Shift range selection, Ctrl/Cmd+A for the current page, and Delete/Backspace.
- Added a confirmation flow and a dedicated API that moves selected originals to the operating-system recycle bin using `send2trash`.
- Recycle-bin support is an explicit dependency. If it is unavailable or an individual move fails, the API reports the failure and never falls back to permanent deletion.
- The image database marks successfully moved files as absent; original files are otherwise read-only.

## IMGTidy milestone 5 — local AI image search

- Added persistent per-image float16 embeddings keyed by model fingerprint in the separate image database.
- Added an opt-in, stoppable background AI embedding worker using the existing local OpenCLIP/SigLIP model manager and CPU fallback.
- Added natural-language semantic search and image-to-image nearest-neighbour API routes.
- Added AI index controls and a semantic search field to the Images workspace.
- Added a storage persistence test for image embeddings.
- AI indexing remains a separate explicit action so users control initial model downloads and compute usage.


## Milestone 7.1 — Used tracking and UI polish

- Updated all selection/accent colors to the IMGTidy dark-blue palette.
- Updated PNG and ICO application branding to the three-bar blue/white/dark-grey mark.
- Added persistent per-image Used state, set when an image is dragged to another application.
- Added Hide used, right-click folder actions, and reset-used actions for a folder or the entire library.
- Added per-folder failed-image counts and blue failure indicators.
- Added a 10-image-per-folder test indexing run and a Show log shortcut.
- Improved image tile sizing, full-width Open/Similar actions, and full parent-folder labels.
- Added additive database migrations for Used state and indexing failure records.
