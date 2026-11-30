# 0.4.9 beta maintenance candidate

Based on the M42 source archive plus the separately supplied public README and NSIS notices, not a fresh checkout of the public repository. The README still links to the published 0.4.8 release until 0.4.9 is published.

- Sidebar sorts the visible folder label, case-insensitively, using natural numeric order. All folders remains separate.
- Both image Add actions share a remembered last selected path in renderer local storage. Cancellation does not change it. Main process validates an absolute existing directory before using it. For multiple selections the last returned path is remembered.
- Single and bulk duplicate exclusion writes must succeed before the local snapshot changes. Remaining groups retain order; singleton groups disappear; if best was removed, first remaining ranked item is recommended. Selection is cleared to prevent accidental deletion. Current page is retained unless no longer valid. The grid is rendered from the snapshot, without another duplicate search. Explicit restore still reruns detection, as do changed search scopes or detection settings.
- Version metadata and CI artifact filename updated. No database schema, model fingerprint, engine dependency or bootstrap changes.

Validation here: four Node headless regression scripts passed; backend unittest discovery ran 44 tests, 43 passed and one optional SVG skipped; version metadata and JavaScript syntax passed. Windows dialog, GUI, installer build and upgrade need real Windows testing.
