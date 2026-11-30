"""Helpers the IMGTidy installer runs inside the new Python environment.

    python -m imgtidy.bootstrap gpu-check
    python -m imgtidy.bootstrap download-models --models siglip2,openclip

Output is plain, line-by-line text because the installer window shows it live.
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from pathlib import Path

from .config import DEFAULTS

# Approximate download sizes, only used for progress messages.
APPROX_GB = {"siglip2": 4.5, "openclip": 1.7}
def say(msg: str = "") -> None:
    print(msg, flush=True)


def _hub_dir() -> Path:
    home = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
    return Path(home) / "hub"


def _dir_size(p: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


class Progress:
    """Prints how much has been downloaded every few seconds."""

    def __init__(self, label: str, approx_gb: float):
        self.label, self.approx = label, approx_gb
        self.stop = threading.Event()
        self.start_size = 0

    def __enter__(self):
        hub = _hub_dir()
        hub.mkdir(parents=True, exist_ok=True)
        self.start_size = _dir_size(hub)
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()
        return self

    def _run(self):
        last = -1.0
        while not self.stop.wait(8):
            gb = (_dir_size(_hub_dir()) - self.start_size) / 1e9
            if gb - last >= 0.05:
                last = gb
                pct = min(99, int(gb / self.approx * 100)) if self.approx else 0
                say(f"    {self.label}: {gb:.2f} GB of about {self.approx:.1f} GB ({pct}%)")

    def __exit__(self, *exc):
        self.stop.set()
        self.t.join(timeout=2)


def download_siglip2(cfg: dict) -> None:
    from .models import validate_model_source
    validate_model_source(cfg)
    from huggingface_hub import snapshot_download
    snapshot_download(cfg["model_id"], allow_patterns=["*.json", "*.safetensors", "*.model", "*.txt"])


def download_openclip(cfg: dict) -> None:
    from .models import validate_model_source
    validate_model_source(cfg)
    try:
        from open_clip import pretrained as P
        pcfg = P.get_pretrained_cfg(cfg["model_name"], cfg["pretrained"])
        path = P.download_pretrained(pcfg)
        if path:
            return
    except Exception as e:  # API differences between open_clip versions
        say(f"  (falling back to a full model load: {type(e).__name__})")
    import open_clip
    open_clip.create_model_and_transforms(cfg["model_name"], pretrained=cfg["pretrained"], device="cpu")


def cmd_download_models(args) -> int:
    keys = [k.strip() for k in args.models.split(",") if k.strip()]
    from .hfcompat import disable_symlinks
    disable_symlinks()
    say(f"  Models will be stored in {_hub_dir().parent}")
    failed = []
    for key in keys:
        label = {"siglip2": "SigLIP 2", "openclip": "OpenCLIP"}.get(key, key)
        say(f"  Getting {label} (about {APPROX_GB.get(key, 0):.1f} GB; already-downloaded parts are skipped) ...")
        t = time.time()
        try:
            with Progress(label, APPROX_GB.get(key, 0)):
                if key == "siglip2":
                    download_siglip2(DEFAULTS["models"]["siglip2"])
                elif key == "openclip":
                    download_openclip(DEFAULTS["models"]["openclip"])
                else:
                    say(f"  Unknown model '{key}', skipped.")
                    continue
            say(f"  {label} ready ({time.time() - t:.0f} s)")
        except Exception as e:
            say(f"  WARNING: {label} could not be downloaded now ({type(e).__name__}: {e}).")
            say("  IMGTidy will download it the first time it is needed.")
            failed.append(key)
    return 0 if not failed else 2


def cmd_gpu_check(_args) -> int:
    return cmd_engine_check(argparse.Namespace(mode="gpu"))


def cmd_engine_check(args) -> int:
    """Check the installed wheel pair and execute real arithmetic in the chosen mode."""
    try:
        import torch
        import torchvision
        say(f"  PyTorch {torch.__version__}; Torchvision {torchvision.__version__}; CUDA build: {torch.version.cuda}")
        if args.mode == "cpu":
            if torch.version.cuda is not None or getattr(torch.version, "hip", None):
                say("  CPU-only mode requires a CPU-only build.")
                return 2
            device = "cpu"
        else:
            if not torch.version.cuda or not torch.cuda.is_available():
                say("  NVIDIA GPU: not available to PyTorch")
                return 2
            device = "cuda"
        x = torch.ones((32, 32), device=device)
        if float((x @ x)[0, 0]) != 32.0:
            raise RuntimeError("FP32 compute check returned an incorrect result")
        if device == "cuda":
            y = x.half()
            if float((y @ y)[0, 0]) != 32.0:
                raise RuntimeError("FP16 compute check returned an incorrect result")
            torch.cuda.synchronize()
            say(f"  NVIDIA GPU ready: {torch.cuda.get_device_name(0)} (FP32 and FP16 passed)")
        else:
            say("  CPU engine ready (FP32 passed)")
        return 0
    except Exception as e:
        say(f"  AI engine check failed: {type(e).__name__}: {e}")
        return 3


def torch_constraints():
    """Preserve exact installed wheel versions, including CUDA local tags."""
    from importlib.metadata import version
    return ''.join(f'{name}=={version(name)}\n' for name in ('torch', 'torchvision'))


def cmd_torch_constraints(args):
    path = Path(args.path)
    current = torch_constraints()
    if args.verify:
        if path.read_text(encoding='ascii') != current:
            say('ERROR: PyTorch or Torchvision changed during library installation.')
            return 1
        say('  PyTorch and Torchvision versions preserved.')
    else:
        path.write_text(current, encoding='ascii')
        say(current.strip())
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="imgtidy.bootstrap")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("download-models")
    d.add_argument("--models", default="siglip2,openclip")
    sub.add_parser("gpu-check")
    e = sub.add_parser("engine-check")
    e.add_argument("--mode", choices=("gpu", "cpu"), required=True)
    c = sub.add_parser("torch-constraints")
    c.add_argument("path")
    c.add_argument("--verify", action="store_true")
    args = p.parse_args(argv)
    return {"download-models": cmd_download_models, "gpu-check": cmd_gpu_check, "engine-check": cmd_engine_check, "torch-constraints": cmd_torch_constraints}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
