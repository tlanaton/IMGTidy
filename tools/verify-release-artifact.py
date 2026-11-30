"""Read-only verification of the installer against its build-generated SHA-256 sidecar."""
import argparse
import hashlib
from pathlib import Path
import re
import sys


def verify(exe):
    exe = Path(exe)
    sidecar = exe.with_name(exe.name + '.sha256')
    match = re.fullmatch(r'([0-9a-fA-F]{64})  ([^\r\n]+)\r?\n?', sidecar.read_text(encoding='ascii'))
    if not match or match[2] != exe.name:
        raise ValueError('Invalid checksum sidecar or wrong installer filename')
    with exe.open('rb') as stream:
        if stream.read(2) != b'MZ':
            raise ValueError('Missing Windows executable header')
        stream.seek(0)
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != match[1].lower():
        raise ValueError('Installer checksum mismatch')
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('installer', type=Path)
    args = parser.parse_args()
    try:
        print('SHA-256 matches:', verify(args.installer))
        print('Integrity only: this does not verify publisher identity or malware safety.')
        return 0
    except (OSError, ValueError) as exc:
        print('Verification failed:', exc, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
