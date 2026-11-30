# IMGTidy

**Find the right image in your local collection.**

IMGTidy is an MIT-licensed Windows desktop image browser and search tool for editors and large image collections, derived from [TokTidy](https://github.com/NovaPMV/Tok-Tidy). This is the 0.4.8 development release candidate (M41), not a public stable release.

## Features

- Local AI text and reference-image search with OpenCLIP, SigLIP 2 or both models; negative queries and colour search.
- Incremental folder indexing, disk-cached thumbnails and configurable background indexing.
- Exact, perceptual and AI duplicate review, reversible exclusions and estimated best-quality recommendations.
- Three-image comparison with zoom and pan, native drag-and-drop into editing tools, and Used markers.
- Open originals in the Windows default viewer; double-click a thumbnail for the internal preview.

## Getting started

Windows 10/11 x64 is the intended platform. An NVIDIA GPU is recommended; CPU installation is available. 16 GB RAM is a design target, not a certified minimum. GPU setup downloads several gigabytes of dependencies. Allow generous free space for temporary downloads, models and the indexed library; actual space varies by wheel version. Internet is needed to install dependencies and download models; inference then runs locally.

**Installer candidate:** build from source following [release instructions](RELEASE_CANDIDATE.md). No compiled installer is included in this ZIP. Install in a dedicated folder, not over a source checkout. The candidate is unsigned.

**Source setup (developers, experimental):** install Python 3.12 x64 and a supported Node.js LTS version (22.12.0 minimum; 24 LTS recommended), run `setup.bat`, then `Start IMGTidy.bat`. This GPU source workflow has not been retested on Windows after the dependency update. For CPU or normal use, prefer the standalone installer. For updates, close IMGTidy, back up program and library data, then extract the new source over the program files. Preserve `.venv`, settings, models and library data.

## Documentation

- [User guide](docs/USER_GUIDE.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Release notes](CHANGELOG.md)
- [Release checklist and build instructions](RELEASE_CANDIDATE.md)
- [Dependency audit](DEPENDENCY_AUDIT.md) and [third-party notices](THIRD_PARTY_NOTICES.md)
- [Security reporting and scope](SECURITY.md)
- [Distribution handoff](docs/DISTRIBUTION.md)
- [Release audit evidence](docs/RELEASE_AUDIT_M41.md)

## Limitations and privacy

Approximate matching can miss duplicates; quality recommendations are estimates. Inspect originals before confirming deletion to the Recycle Bin. Indexing does not change originals. Cached previews are not backups. Optional decoders have format limitations; see the user guide. The 500,000-record synthetic benchmark in `BENCHMARK_M32.txt` is not a real-photo accuracy guarantee or a Windows performance certification. Setup and optional decoder/model downloads contact external services. The application is intended for local use, not exposure of its backend over a network.

## Credits

Derived from TokTidy, copyright 2026 The TokTidy authors. IMGTidy modifications are MIT licensed. See [LICENSE](LICENSE), the [original licence](docs/TOKTIDY-LICENSE.txt), and [third-party notices](THIRD_PARTY_NOTICES.md). The project is independent of the software vendors mentioned here.
