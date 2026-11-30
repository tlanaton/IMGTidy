# Security

This is a pre-release candidate, not a security-certified application. The backend is intended only for local use. Do not expose it to a network. Install only from trusted builds and open trusted images, particularly optional decoder formats.

For a suspected vulnerability, contact the repository maintainer privately (use GitHub private vulnerability reporting if enabled). Do not disclose tokens, private image paths or exploit details publicly. Include the candidate version, reproduction steps and redacted logs. No dedicated security email or response SLA has been established.

Release gates include actual CPU/GPU dependency scans, Electron/Chromium advisories, native decoder and CUDA review, download integrity, and destructive-operation regression testing. See [DEPENDENCY_AUDIT.md](DEPENDENCY_AUDIT.md). The 2026-11-30 scans reported no known findings in covered updated Python packages and candidate npm tree; see docs/RELEASE_AUDIT_M41.md for scope and unresolved coverage.
