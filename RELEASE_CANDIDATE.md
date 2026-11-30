# Release candidate — 0.4.9 maintenance update

Build on Windows x64 with Unicode NSIS 3 using `installer\build.bat`. The output is `dist\IMGTidy-Setup-0.4.9.exe`, checksum and build log. Alternatively run the manual Windows installer candidate GitHub Actions workflow (not yet executed). No compiled or signed installer is bundled. Keep the working installation separate from source.

See [distribution handoff](docs/DISTRIBUTION.md) for final acceptance, licensing, signing and GitHub release steps. See [audit evidence](docs/RELEASE_AUDIT_M41.md) for the Windows security and licence inventory.

| Check | Status |
|---|---|
| Prior Windows installs, uninstall and 0.4.7 → 0.4.8 upgrade | User reported passed |
| M40.3.2 CUDA repair and OpenCLIP CUDA | User reported passed |
| M40.1 CPU embedding compatibility | Passed on supplied samples |
| M40.4 / M40.5 scans | No findings in covered updated packages; native coverage incomplete |
| Audited npm lockfile | Integrated; developer install not yet tested |
| Final clean CPU and GPU installation, upgrade, offline search, uninstall | Pending |
| SigLIP 2 CUDA | Pending explicit confirmation |
| Native licence/security review, optional decoders and model suitability | Pending |
| Signing and final artifact check | Pending |
| Intermittent installer restart | Known issue; monitor |

Do not claim stable release or full security/licensing clearance. Recommended initial release is a pre-release after gates are reviewed. Historical acceptance instructions remain in docs/UPGRADE_ACCEPTANCE.md and docs/HISTORICAL_RELEASE_CHECKLIST.md.
