# Third-party software

IMGTidy's own code is MIT licensed (see `LICENSE`). The installer uses the
following components from their official sources at build or install time. Their binaries and weights are not
part of this source repository, and each keeps its own license.

| Component | Used for | License | Source |
|---|---|---|---|
| Electron | App window | MIT (Chromium parts: BSD and others) | github.com/electron/electron |
| rcedit | Sets the IMGTidy icon on the app executable | MIT | github.com/electron/rcedit |
| uv | Installs Python and libraries | MIT / Apache-2.0 | github.com/astral-sh/uv |
| Python (python-build-standalone) | Runs the engine | PSF License | github.com/astral-sh/python-build-standalone |
| PyTorch, torchvision | Runs the AI models | Multiple licences (see installed wheel notices; CUDA builds include NVIDIA libraries under NVIDIA's terms) | pytorch.org |
| Hugging Face Transformers, huggingface_hub | Loads SigLIP 2 | Apache-2.0 | github.com/huggingface |
| OpenCLIP (open_clip_torch) | Loads OpenCLIP | MIT | github.com/mlfoundations/open_clip |
| FastAPI, Uvicorn | Local engine server | MIT / BSD-3-Clause | fastapi.tiangolo.com |
| NumPy, Pillow, RapidFuzz, psutil, tqdm | Various | BSD / MIT-CMU / MIT | PyPI |

## AI models (downloaded from Hugging Face)

| Model | Used for | License |
|---|---|---|
| google/siglip2-so400m-patch14-224 | Search by description or picture | Apache-2.0 |
| laion/CLIP-ViT-L-14-DataComp.XL-s13B-b90K (OpenCLIP) | Search by description or picture | MIT |

Model card licence declarations checked 2026-11-29:
- https://huggingface.co/google/siglip2-so400m-patch14-224 (Apache-2.0)
- https://huggingface.co/laion/CLIP-ViT-L-14-DataComp.XL-s13B-b90K (MIT)

Model weights are downloaded separately, not bundled in this source archive. Preserve applicable copyright, licence and notice files if redistributing weights. This is a model-card review, not a complete audit of transitive dependencies, training data, or distribution obligations. Existing installations may retain legacy FFmpeg and Whisper components under their original licences.

IMGTidy is an independent project and is not affiliated with, endorsed by, or
connected to TikTok, ByteDance, Adobe, or any other company mentioned here.

## Upstream attribution and additional review items (M36)

IMGTidy derives from [TokTidy](https://github.com/NovaPMV/Tok-Tidy). The original MIT notice, copyright 2026 The TokTidy authors, is retained in `LICENSE` and `docs/TOKTIDY-LICENSE.txt`, copied from the supplied upstream source archive.

Additional declared components requiring exact installed-version review: sentencepiece, protobuf, Send2Trash, pillow-heif, rawpy (including LibRaw), resvg_py and defusedxml. Review native binaries and their notices separately. NSIS is a build tool; review the installer stub's applicable notices. This is an inventory extension, not an independent verification of all licences. The installer payload embeds rcedit and downloads other runtime components; retain the applicable rcedit notice with release artifacts. Review CUDA and Chromium native notices, model revision licences, and any inherited assets before publication. No model weights or runtime libraries are included in this source ZIP.

## Distribution notes (M41, 2026-11-30)

The installer embeds rcedit 2.0.0 and the NSIS stub; the other runtime components and weights are fetched from upstream at installation or on demand. Retain the installed upstream notices and do not strip wheel `.dist-info/licenses` directories or Electron's `LICENSE.electron.txt` and `LICENSES.chromium.html`. The installed wheel inventory is listed in `docs/RELEASE_AUDIT_M41.md`.

- NVIDIA CUDA terms: https://docs.nvidia.com/cuda/eula/index.html — distinguish direct upstream download from redistribution; do not mirror or bundle CUDA wheels/DLLs until the exact component terms have been reviewed.
- NSIS applicable licences: https://nsis.sourceforge.io/License — preserve notices for the selected compressor and plugins; review the actual compiler distribution.
- SentencePiece: https://github.com/google/sentencepiece/blob/master/LICENSE and Tokenizers: https://github.com/huggingface/tokenizers/blob/main/LICENSE — Apache-2.0 declarations; exact installed versions have no notice paths in the audit, so check upstream release notices before any bundling.
- certifi and tqdm declare MPL-2.0 (tqdm also MIT); review applicable file-level obligations if distributing these packages rather than downloading them.
- The OpenCLIP model card declares MIT but describes deployed use as out of scope and discourages constrained image search without thorough in-domain testing with a fixed class taxonomy. Licence permission is distinct from model-card recommendations. Review suitability and document intended use before public distribution. SigLIP 2 declares Apache-2.0. Neither model is bundled; no complete model revision or training-data rights review is claimed.

### rcedit 2.0.0 licence

Source: https://raw.githubusercontent.com/electron/rcedit/v2.0.0/LICENSE

Copyright (c) 2013 GitHub Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
