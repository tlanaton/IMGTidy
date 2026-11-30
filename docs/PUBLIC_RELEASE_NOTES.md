# IMGTidy 0.4.8 — public beta (draft)

IMGTidy is a free, MIT-licensed Windows desktop tool for finding and organising images in large local collections, derived from TokTidy. It is designed for editing workflows and keeps image indexing and AI inference local after setup.

## Features

- Search by text, reference images or colour; use negative search terms and switch between available AI models.
- Index folders incrementally with configurable background performance and cached thumbnails.
- Review exact, visual and AI-assisted duplicates; deletion requires confirmation and uses the Recycle Bin.
- Compare up to three images, mark images as Used, drag originals into compatible editing applications and open originals in the default viewer.

## Installation

Download the Windows x64 setup and its SHA-256 checksum from the release assets. Install into a dedicated folder (not a source checkout). Internet access is required for runtime dependencies and model downloads, which may total several gigabytes. NVIDIA GPU acceleration and CPU mode are available. Check Settings → Search & AI → GPU for device status. See the README and user guide.

## Important beta limitations

The installer is unsigned unless explicitly stated otherwise in the final release. Windows or antivirus products may show additional checks; keep protection enabled and verify the source and checksum. Duplicate suggestions and AI search results can be incorrect: inspect originals before deleting. The synthetic 500,000-record benchmark is not a guarantee of real-library performance. Optional image formats have decoder limitations. Model-use limitations and third-party terms are documented in THIRD_PARTY_NOTICES.md. Use on non-critical test libraries first and keep backups.

Report reproducible issues on GitHub with redacted logs. Report security concerns privately. This is a draft; publish only after the distribution checklist has been reviewed.
