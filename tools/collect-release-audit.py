"""Collect release evidence using the target interpreter, without modifying its packages."""
import argparse
import datetime
import json
from pathlib import Path
import subprocess
import sys
import sysconfig

ROOT = Path(__file__).resolve().parents[1]


def run(command, log, timeout=900):
    try:
        p = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
        log.write_text(p.stdout + '\n--- stderr ---\n' + p.stderr, encoding='utf-8')
        return p.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.write_text(str(exc), encoding='utf-8')
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--offline', action='store_true', help='Inventory only; no network or audit environment')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    summary = {'timestamp_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
               'target_python': sys.executable, 'site_packages': sysconfig.get_path('purelib'),
               'inventory': 'incomplete', 'vulnerability_audit': 'not run'}
    def save():
        (out / 'collection-summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    code = run([sys.executable, str(ROOT/'tools/dependency-inventory.py'), '--output', str(out/'dependency-report.json')], out/'inventory.log')
    summary['inventory'] = 'collected' if code == 0 else 'incomplete'
    save()
    if args.offline or code != 0:
        return 0 if code == 0 else 1
    # The disposable scanner environment is outside the target environment.
    env = out/'audit-env'
    py = env/('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    code = run([sys.executable, '-m', 'venv', str(env)], out/'audit-env.log', 300)
    if code == 0:
        code = run([str(py), '-m', 'pip', '--isolated', 'install', '--index-url', 'https://pypi.org/simple', 'pip-audit'], out/'audit-install.log')
    if code != 0:
        summary['vulnerability_audit'] = 'incomplete: scanner setup failed'
    else:
        code = run([str(py), str(ROOT/'tools/release-vulnerability-audit.py'), '--site-packages', summary['site_packages'], '--output', str(out/'scans')], out/'audit-run.log', 1900)
        summary['vulnerability_audit'] = 'no findings reported' if code == 0 else 'findings or incomplete; review scans/summary.json'
        coverage_code = run([str(py), str(ROOT/'tools/audit-coverage.py'), '--target', str(args.target.resolve()), '--inventory', str(out/'dependency-report.json'), '--output', str(out/'coverage')], out/'coverage.log', 1000)
        summary['supplemental_coverage'] = 'completed; see coverage/coverage-summary.json' if coverage_code == 0 else 'findings or incomplete; review coverage reports'
        if coverage_code != 0:
            code = 1
    save()
    print(json.dumps(summary, indent=2))
    return 0 if code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
