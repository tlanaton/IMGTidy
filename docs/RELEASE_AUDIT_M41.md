# Release audit evidence — M41

Evidence from user-provided Windows reports dated 2026-11-30 (M40.4 and M40.5). Personal paths are deliberately omitted. These are observations at that time, not a new live scan.

- Python: 58 packages, 56 scanned with no findings, two skipped due to CUDA suffix. setuptools 84.2.1 and Transformers 5.24.1 have no reported findings.
- Supplemental scan: torch 2.15.0 and torchvision 0.29.2 base versions have no reported findings. The installed wheels are +cu132; native CUDA components remain outside coverage.
- Electron executable version metadata matched 44.11.6; not proof of binary integrity.
- Candidate npm audit: 0 findings, 13 dependencies reported by npm, legacy extract-zip absent. The exact candidate manifest and lockfile from the user's archive are now integrated without editing. npm warned Node 18.20.8 was below the >=22.12.0 requirement. Full npm installation/runtime has not been tested.
- User reported successful M40.3.2 install and OpenCLIP CUDA on RTX 3080. SigLIP 2 CUDA not yet explicitly confirmed.
- No claim of a complete security or legal clearance. Native CUDA, CPU environment, optional decoders, final binary, asset rights and model suitability remain gates.

Lockfile SHA-256: `570ad40d118fdf9fc7678a73a6f2124b7bf586a9a5136a595c10eb892b60f9a1`

## Installed Python licence inventory

Declarations as reported by installed metadata; not an independent interpretation or verification of each licence. Notice counts are file paths in the inventory, not proof that all required copyright notices are present.

| Package | Version | Declared licence / classifier | Notice paths |
|---|---|---|---:|
| annotated-doc | 0.0.7 | MIT | 1 |
| annotated-types | 0.8.0 | MIT | 1 |
| anyio | 4.16.0 | MIT | 1 |
| certifi | 2026.11.20 | MPL-2.0 | 1 |
| charset-normalizer | 3.5.3 | MIT | 1 |
| click | 8.5.1 | BSD-3-Clause | 1 |
| colorama | 0.4.6 | License :: OSI Approved :: BSD License | 1 |
| fastapi | 0.165.0 | MIT | 1 |
| filelock | 4.2.4 | MIT | 1 |
| fsspec | 2026.9.0 | BSD-3-Clause | 1 |
| ftfy | 6.3.1 | Apache-2.0 | 1 |
| h11 | 0.16.0 | MIT | 1 |
| hf-xet | 1.8.0 | Apache-2.0 | 1 |
| httpcore2 | 2.17.0 | BSD-3-Clause | 1 |
| httpx2 | 2.17.0 | BSD-3-Clause | 1 |
| huggingface_hub | 2.5.0 | Apache-2.0 | 1 |
| idna | 3.20 | BSD-3-Clause | 1 |
| Jinja2 | 3.1.6 | License :: OSI Approved :: BSD License | 1 |
| markdown-it-py | 4.3.0 | License :: OSI Approved :: MIT License | 2 |
| MarkupSafe | 3.0.3 | BSD-3-Clause | 1 |
| mdurl | 0.1.2 | License :: OSI Approved :: MIT License | 1 |
| mpmath | 1.3.0 | BSD | 1 |
| networkx | 3.7 | BSD-3-Clause | 1 |
| numpy | 2.5.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | 20 |
| open_clip_torch | 3.3.0 | MIT | 1 |
| opentelemetry-api | 1.45.2 | Apache-2.0 | 1 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | 3 |
| pillow | 13.0.0 | MIT-CMU | 1 |
| protobuf | 7.36.2 | 3-Clause BSD License | 1 |
| psutil | 7.2.2 | BSD-3-Clause | 1 |
| pydantic | 2.14.4 | MIT | 1 |
| pydantic_core | 2.50.5 | MIT | 1 |
| Pygments | 2.21.0 | BSD-2-Clause | 1 |
| PyYAML | 6.0.4 | MIT | 1 |
| RapidFuzz | 3.14.6 | MIT | 1 |
| regex | 2026.11.30 | Apache-2.0 AND CNRI-Python | 1 |
| requests | 2.34.2 | Apache-2.0 | 2 |
| rich | 15.0.0 | MIT | 1 |
| safetensors | 0.8.0 | License :: OSI Approved :: Apache Software License | 1 |
| Send2Trash | 2.2.0 | BSD-3-Clause | 1 |
| sentencepiece | 0.2.3 | Apache-2.0 | 0 |
| setuptools | 84.2.1 | MIT | 17 |
| shellingham | 1.5.4 | ISC License | 1 |
| starlette | 1.10.0 | BSD-3-Clause | 1 |
| sympy | 1.14.0 | BSD | 2 |
| timm | 1.0.31 | Apache-2.0 | 1 |
| tokenizers | 0.23.3 | License :: OSI Approved :: Apache Software License | 0 |
| torch | 2.15.0+cu132 | Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib | 65 |
| torchvision | 0.29.2+cu132 | BSD | 1 |
| tqdm | 4.70.1 | MPL-2.0 AND MIT | 1 |
| transformers | 5.24.1 | Apache 2.0 License | 1 |
| truststore | 0.10.5 | MIT | 1 |
| typer | 0.29.3 | MIT | 2 |
| typing-inspection | 0.4.5 | MIT | 1 |
| typing_extensions | 4.16.0 | PSF-2.0 | 1 |
| urllib3 | 2.8.0 | MIT | 1 |
| uvicorn | 0.55.0 | BSD-3-Clause | 1 |
| wcwidth | 0.9.5 | License :: OSI Approved :: MIT License | 1 |

SentencePiece and Tokenizers have no recorded notice paths. Review exact upstream notices before any redistribution. See THIRD_PARTY_NOTICES.md.
