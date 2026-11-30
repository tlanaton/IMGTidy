"""Supplemental audit: installed executable metadata, CUDA base versions, candidate npm lock.
Never installs packages into the target or changes source manifests.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def dump(path, data):
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')


def run(command, cwd, log):
    try:
        p = subprocess.run(command, cwd=cwd, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=300)
        log.write_text(p.stderr, encoding='utf-8')
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        log.write_text(str(e), encoding='utf-8')
        return None, ''


def cuda_requirements(inventory):
    records = []
    for d in inventory['python_installed']:
        if d['name'].lower() in ('torch', 'torchvision'):
            match = re.fullmatch(r'(\d+\.\d+\.\d+)\+cu\d+', d['version'])
            if match:
                records.append({'name': d['name'].lower(), 'installed': d['version'], 'base': match[1]})
    return records


def audit_status(code, raw, expected):
    try:
        deps = json.loads(raw)['dependencies']
        if any(d.get('vulns') for d in deps):
            return 'findings'
        actual = {(d['name'], d.get('version')) for d in deps if 'vulns' in d and not d.get('skip_reason')}
        return 'no findings reported (base versions only)' if code == 0 and actual == expected else 'incomplete'
    except (ValueError, KeyError, TypeError):
        return 'incomplete'


def candidate_status(code, raw, lock, version):
    try:
        data = json.loads(raw)
        if data.get('error') or 'vulnerabilities' not in data or 'metadata' not in data:
            return 'incomplete'
        if data['vulnerabilities']:
            return 'findings'
        packages = lock['packages']
        if packages['node_modules/electron']['version'] != version or any(k.endswith('/extract-zip') and not k.endswith('@electron-internal/extract-zip') for k in packages):
            return 'incomplete: unexpected dependency tree'
        return 'no findings reported' if code == 0 else 'incomplete'
    except (ValueError, KeyError, TypeError):
        return 'incomplete'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--target', type=Path, required=True)
    p.add_argument('--inventory', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    out = a.output.resolve(); out.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parents[1]
    inventory = json.loads(a.inventory.read_text(encoding='utf-8'))
    version = re.search(r"\$ElectronVersion\s*=\s*'([^']+)'", (root/'installer/bootstrap.ps1').read_text(encoding='utf-8')).group(1)
    result = {'electron_expected': version, 'electron_file_version': None, 'electron_metadata_status': 'incomplete',
              'cuda_base_status': 'incomplete', 'candidate_npm_status': 'incomplete',
              'limitations': 'File version is metadata, not a binary integrity proof. CUDA base scans do not cover CUDA-specific native libraries. Candidate lock is not the installed runtime or the committed lock.'}
    exe = a.target.resolve()/'IMGTidy.exe'
    if sys.platform == 'win32' and exe.is_file():
        # Pass path through environment, not interpolated PowerShell source.
        os.environ['IMGTIDY_AUDIT_EXE'] = str(exe)
        code, raw = run(['powershell.exe','-NoProfile','-NonInteractive','-Command', '(Get-Item -LiteralPath $env:IMGTIDY_AUDIT_EXE).VersionInfo.FileVersion'], out, out/'electron.stderr.txt')
        result['electron_file_version'] = raw.strip()
        result['electron_metadata_status'] = 'matches expected' if code == 0 and raw.strip() in (version, version+'.0') else 'incomplete or mismatch'
    records = cuda_requirements(inventory)
    dump(out/'cuda-version-map.json', records)
    if {r['name'] for r in records} == {'torch','torchvision'} and len(records) == 2:
        req = out/'cuda-base-requirements.txt'
        req.write_text(''.join(f"{r['name']}=={r['base']}\n" for r in records), encoding='utf-8')
        code, raw = run([sys.executable,'-m','pip_audit','--no-deps','--disable-pip','-r',str(req),'--format','json'], out, out/'cuda-base.stderr.txt')
        (out/'cuda-base.json').write_text(raw, encoding='utf-8')
        result['cuda_base_status'] = audit_status(code, raw, {(r['name'],r['base']) for r in records})
    npm = shutil.which('npm.cmd' if sys.platform == 'win32' else 'npm')
    if npm:
        candidate = out/'npm-candidate'; candidate.mkdir()
        manifest = json.loads((root/'app/package.json').read_text(encoding='utf-8'))
        manifest['devDependencies']['electron'] = version
        dump(candidate/'package.json', manifest)
        code, raw = run([npm,'install','--package-lock-only','--ignore-scripts','--no-audit','--no-fund','--registry=https://registry.npmjs.org','--fetch-retries=0'], candidate, out/'npm-resolve.stderr.txt')
        (out/'npm-resolve.stdout.txt').write_text(raw, encoding='utf-8')
        lockpath = candidate/'package-lock.json'
        if code == 0 and lockpath.is_file():
            code, raw = run([npm,'audit','--package-lock-only','--json','--registry=https://registry.npmjs.org','--fetch-retries=0'], candidate, out/'npm-candidate.stderr.txt')
            (out/'npm-candidate.json').write_text(raw, encoding='utf-8')
            result['candidate_npm_status'] = candidate_status(code, raw, json.loads(lockpath.read_text(encoding='utf-8')), version)
    dump(out/'coverage-summary.json', result)
    print(json.dumps(result, indent=2))
    return 0 if result['electron_metadata_status']=='matches expected' and result['cuda_base_status']=='no findings reported (base versions only)' and result['candidate_npm_status']=='no findings reported' else 1


if __name__ == '__main__':
    sys.exit(main())
