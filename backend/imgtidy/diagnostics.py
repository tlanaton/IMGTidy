"""Installation checks, shared by `imgtidy doctor` and the app's Diagnostics tab."""
from __future__ import annotations

import platform
import sqlite3
import sys

from . import __version__


def ai_device_status(loaded=None):
    info = {"device": "unknown", "gpu": None, "cuda": None, "loaded": loaded or {}}
    try:
        import torch
        info["cuda"] = torch.version.cuda
        info["torch"] = torch.__version__
        if torch.cuda.is_available():
            info["gpu"] = torch.cuda.get_device_name(0)
            info["device"] = "cuda"
        else:
            info["device"] = "cpu"
    except Exception as exc:
        info["error"] = str(exc)
    return info


def run_checks(test_whisper: bool = False) -> list[tuple[str, str]]:
    """Returns (status, message) pairs; status is OK, FAIL or NOTE."""
    out: list[tuple[str, str]] = []
    add = lambda st, msg: out.append((st, msg))  # noqa: E731

    add("NOTE", f"IMGTidy {__version__} | Python {sys.version.split()[0]} | {platform.platform()}")
    try:
        import torch
        cuda = torch.cuda.is_available()
        add("OK" if cuda else "NOTE", f"PyTorch {torch.__version__}, CUDA available: {cuda}")
        if cuda:
            name = torch.cuda.get_device_name(0)
            vram = torch.cuda.get_device_properties(0).total_memory / 2**30
            x = torch.ones(256, 256, device="cuda") @ torch.ones(256, 256, device="cuda")
            good = float(x[0, 0]) == 256.0
            add("OK" if good else "FAIL", f"GPU: {name} ({vram:.1f} GB), compute test {'passed' if good else 'FAILED'}")
    except ImportError:
        add("FAIL", "PyTorch is not installed")
    except Exception as e:
        add("FAIL", f"GPU test failed: {e}")

    for mod, label in (("transformers", "transformers (SigLIP 2)"), ("open_clip", "open_clip (OpenCLIP)"),
                       ("fastapi", "fastapi"),
                       ("uvicorn", "uvicorn"), ("rapidfuzz", "rapidfuzz"), ("psutil", "psutil")):
        try:
            m = __import__(mod)
            add("OK", f"{label} {getattr(m, '__version__', '')}")
        except Exception as e:
            add("FAIL", f"{label} could not be loaded ({type(e).__name__}: {e})")

    c = sqlite3.connect(":memory:")
    try:
        c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        add("OK", f"SQLite {sqlite3.sqlite_version} with full-text search")
    except sqlite3.OperationalError:
        add("NOTE", "SQLite has no FTS5 (not required for image search)")

    if test_whisper:
        add("NOTE", "Speech diagnostics are no longer supported by IMGTidy.")
    return out
