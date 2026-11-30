"""Stage verified release assets into a NEW directory; never publish or sign."""
import argparse
import json
import shutil
import sys
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec

ROOT = Path(__file__).resolve().parents[1]
spec = spec_from_file_location('verifier', ROOT / 'tools/verify-release-artifact.py')
verifier = module_from_spec(spec)
spec.loader.exec_module(verifier)


def stage(root, output):
    root, output = Path(root), Path(output)
    version = json.loads((root / 'app/package.json').read_text())['version']
    exe = root / 'dist' / f'IMGTidy-Setup-{version}.exe'
    digest = verifier.verify(exe)
    sources = [exe, exe.with_name(exe.name + '.sha256'), root / 'THIRD_PARTY_NOTICES.md', root / 'LICENSE']
    for source in sources:
        if not source.is_file():
            raise ValueError(f'Missing asset: {source.name}')
    output.mkdir(parents=True, exist_ok=False)
    try:
        for source in sources:
            shutil.copyfile(source, output / source.name)
        if verifier.verify(output / exe.name) != digest:
            raise ValueError('Staged installer changed')
    except Exception:
        shutil.rmtree(output)
        raise
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist/public-beta-assets')
    args = parser.parse_args()
    try:
        print('Verified SHA-256:', stage(ROOT, args.output))
        print('Assets:', args.output)
        print('Staging only. Signing, acceptance, security and licence gates remain manual.')
        return 0
    except (OSError, ValueError) as exc:
        print('Staging failed:', exc, file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
