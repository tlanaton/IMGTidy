"""Read-only inventory of installed Python distributions and declared npm packages.
Run using the application's Python interpreter; does not import packages or use the network.
Metadata is self-reported, not a legal determination or a vulnerability scan.
"""
import argparse
import importlib.metadata as metadata
import json
from pathlib import Path
import platform
import sys


def inventory(root):
    python = []
    for dist in metadata.distributions():
        m = dist.metadata
        name = m.get('Name')
        if not name:
            continue
        files = [str(p) for p in (dist.files or ()) if any(x in p.name.lower() for x in ('license', 'licence', 'copying', 'notice'))]
        python.append({'name': name, 'version': dist.version,
                       'license_expression': m.get('License-Expression'),
                       'license': m.get('License'),
                       'license_classifiers': [v for v in m.get_all('Classifier', []) if v.startswith('License ::')],
                       'notice_paths': files, 'requires': dist.requires or []})
    lock = json.loads((root / 'app/package-lock.json').read_text(encoding='utf-8'))
    npm = [{'path': path, 'version': item.get('version'), 'license': item.get('license'),
            'integrity': item.get('integrity'), 'dev': item.get('dev', False)}
           for path, item in lock['packages'].items() if path]
    return {'python_version': platform.python_version(), 'platform': platform.platform(),
            'python_executable': sys.executable, 'python_installed': sorted(python, key=lambda x: x['name'].lower()),
            'npm_lockfile_declared': npm,
            'limitations': 'Python metadata reflects this interpreter; npm records are declarations, not installed files. Native DLLs, runtime downloads and AI weights need separate review.'}

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New JSON report path (existing files are not overwritten)')
    args = parser.parse_args()
    result = inventory(Path(__file__).resolve().parents[1])
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
        f.write('\n')
    print(f"Recorded {len(result['python_installed'])} Python distributions and {len(result['npm_lockfile_declared'])} npm lockfile entries.")
