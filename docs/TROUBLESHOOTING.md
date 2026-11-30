# Troubleshooting

| Symptom | What to check |
|---|---|
| Setup fails | Keep the build or session log; verify the download checksum and free disk space. Build in a separate source folder with NSIS installed. |
| Wizard appears to restart | This intermittent issue remains unresolved. If setup completes, no action is required. If it repeats, retain all `%TEMP%\\IMGTidy-M34-8-1-*.log` files and any step logs. |
| AI search unavailable | Check model downloads and selected model, GPU driver compatibility and backend diagnostics. CPU is an alternative. |
| Images missing | Verify folder paths and library location, scan/index changes, inspect Failed images. Do not delete the database to troubleshoot. |
| Open fails | Check the original still exists and has a Windows file association. |
| Slow indexing | Use Background profile, lower batch size or pause while editing. |
| Uninstall leaves data | Models are retained unless explicitly selected; library and settings are preserved. Modified/unowned files may remain. Older installations may require inventory repair. |

For source setup failures also see [SETUP_TROUBLESHOOTING.txt](../SETUP_TROUBLESHOOTING.txt). Before sharing logs, redact usernames, local paths, tokens and private filenames. Never send an entire private image library for a bug report.

### GPU detection

Open Settings > Search & AI > GPU. Refresh after an AI search to see the device of loaded models. Diagnostics > Run checks performs a GPU computation test. If an NVIDIA installation reports CPU-only PyTorch, rerun the M40.3 or newer installer with NVIDIA GPU selected; setup now verifies and repairs the installed engine. If it fails, retain the setup log. Do not disable antivirus or install a separate CUDA toolkit merely to repair a CPU-only wheel.
