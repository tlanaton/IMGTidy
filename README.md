# IMGTidy

**Find the right image in your local collection.**

IMGTidy is a free, open-source AI image search and organisation tool for Windows, designed for video editors, creators and anyone managing large image libraries. Search by describing what you want, find visually similar images, review duplicates and compare originals — with AI processing running on your own computer.

[![Download public beta](https://img.shields.io/badge/Download-Windows%20Beta-2563eb?style=for-the-badge)](https://github.com/tlanaton/IMGTidy/releases/tag/v0.4.8-beta.1)
[![Licence: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**Current release:** [0.4.8 Public Beta](https://github.com/tlanaton/IMGTidy/releases/tag/v0.4.8-beta.1) · Windows 10/11 x64 · NVIDIA GPU or CPU

## Features

| Feature | Description |
| --- | --- |
| AI image search | Find images using natural language with OpenCLIP, SigLIP 2 or both models. |
| Negative queries | Lower the ranking of unwanted subjects or concepts. |
| Search by image | Use a reference picture to find similar images in your library. |
| Colour search | Find images based on a selected colour. |
| Duplicate detection | Review exact, perceptual and AI matches, with adjustable similarity and estimated best-quality recommendations. |
| Image comparison | Compare up to three originals side by side with zoom, pan and optional synchronisation. |
| Large libraries | Incremental indexing, persistent thumbnail caching and configurable background processing. |
| Editing workflow | Drag originals into compatible editing applications and track previously used images. |
| Local AI | NVIDIA GPU acceleration or CPU processing, with offline inference after setup. |

## Download and install

1. Open the [public beta release page](https://github.com/tlanaton/IMGTidy/releases/tag/v0.4.8-beta.1).
2. Download `IMGTidy-Setup-0.4.8.exe` from **Assets**.
3. Run the installer and choose a dedicated installation folder. Do not install over a source checkout.
4. Select NVIDIA GPU mode or CPU mode and download your preferred AI models.
5. Launch IMGTidy and add your image folders.

**Important:** The beta installer is unsigned, so Windows or antivirus software may show additional security warnings. Download only from this repository. A SHA-256 checksum is supplied alongside the installer for integrity verification; it does not authenticate the publisher. Do not disable antivirus protection to install the application.

### System requirements

- **OS:** Windows 10 or 11, 64-bit (intended platform).
- **Memory:** 16 GB RAM is the design target, not a certified minimum.
- **GPU:** A compatible NVIDIA CUDA GPU is recommended for faster indexing and search. CPU mode is available.
- **Storage:** Allow generous free space for dependencies, models, temporary downloads, thumbnails and embeddings. GPU setup can download several gigabytes.
- **Internet:** Required for initial setup and additional model or decoder downloads. AI inference runs locally once the required files are installed.

## Getting started

1. Use **+ Add** to register folders, then select **Index new images** to build the searchable library.
2. Enter a description such as `sunset over mountains` and choose an AI model. You can also use a negative query, a reference image or colour search.
3. Browse results, open an original in your default Windows viewer or double-click to preview it inside IMGTidy.
4. Switch to **Duplicates** to review possible duplicates, or use the comparison dock to inspect up to three images together.

Background indexing can be paused or adjusted to suit your editing workload. See the [user guide](docs/USER_GUIDE.md) for more information.

### Supported image formats

JPEG, PNG, WebP, BMP, TIFF, GIF, ICO and AVIF, plus PSD previews where supported. Optional HEIC/HEIF and RAW decoders can be installed in Settings. Basic SVG support is restricted for security; see the user guide for limitations.

## Privacy and safety

AI image analysis and search run locally. Your image collection is not uploaded to a cloud AI service for analysis. Setup and optional downloads contact external providers.

Indexing and thumbnail-cache maintenance do not modify original images. Duplicate deletion requires confirmation and targets the Windows Recycle Bin. Always inspect the original files and keep backups of important collections. Duplicate matches can be missed or incorrect, and quality recommendations are estimates.

IMGTidy is an experimental public beta intended for non-critical local use. AI results may be inaccurate, incomplete or biased. Do not expose the local backend to a network. OpenCLIP and SigLIP 2 remain subject to upstream licences and model-card usage guidance. Dependency scans on 30 November 2026 reported no findings in the updated packages successfully audited; native binary security coverage remains incomplete.

## Documentation and support

- [User guide](docs/USER_GUIDE.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Changelog](CHANGELOG.md)
- [Releases and downloads](https://github.com/tlanaton/IMGTidy/releases)
- [Report a bug or suggest a feature](https://github.com/tlanaton/IMGTidy/issues)
- [Security policy](SECURITY.md) — report suspected vulnerabilities privately rather than posting exploit details in public issues.

When reporting a bug, include the application version, Windows version, CPU/GPU mode and reproduction steps. Remove personal file paths and other sensitive information from logs before sharing them.

## Building from source

The standalone installer is recommended for normal use. Developers can install Python 3.12 x64 and a supported Node.js LTS release (22.12.0 minimum; Node.js 24 LTS recommended), run `setup.bat`, then `Start IMGTidy.bat`. The updated GPU source setup workflow has not been fully retested on Windows.

To build the standalone Windows installer, see the [build instructions](RELEASE_CANDIDATE.md) and [distribution documentation](docs/DISTRIBUTION.md). Back up program and library data before updating.

## Licence and credits

IMGTidy is distributed under the [MIT licence](LICENSE), without warranty.

Derived from [TokTidy](https://github.com/NovaPMV/Tok-Tidy), copyright 2026 The TokTidy authors. See the [original licence](docs/TOKTIDY-LICENSE.txt), [third-party notices](THIRD_PARTY_NOTICES.md) and [NSIS licence notices](nsis-notices/).

IMGTidy uses OpenCLIP, SigLIP 2, PyTorch, Electron and other open-source and third-party components. Their respective licences and usage guidance apply. IMGTidy is an independent project and is not affiliated with the software vendors mentioned here.
