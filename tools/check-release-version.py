"""Check the version metadata used by source and installer builds."""
import ast
import json
import re
from pathlib import Path


def check(root):
    app = json.loads((root / 'app/package.json').read_text())
    lock = json.loads((root / 'app/package-lock.json').read_text())
    tree = ast.parse((root / 'backend/imgtidy/__init__.py').read_text())
    backend = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == '__version__' for t in n.targets))
    nsis = re.search(r'^\s*!define VERSION "([^"]+)"', (root / 'installer/IMGTidy.nsi').read_text(), re.M).group(1)
    versions = {'app': app['version'], 'lock': lock['version'], 'lock root': lock['packages']['']['version'],
                'backend': backend, 'NSIS default': nsis}
    if not re.fullmatch(r'\d+\.\d+\.\d+', app['version']) or len(set(versions.values())) != 1:
        raise ValueError(f'Inconsistent release metadata: {versions}')
    return app['version']


if __name__ == '__main__':
    print('PASS: release metadata agrees on ' + check(Path(__file__).resolve().parents[1]))
