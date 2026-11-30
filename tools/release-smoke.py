"""Isolated live API check using the supplied Python interpreter (no AI downloads)."""
import argparse
import json
import os
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', type=Path, default=Path(__file__).resolve().parents[1] / 'backend')
    args = parser.parse_args()
    backend = args.backend.resolve()
    if not (backend / 'imgtidy' / 'server.py').is_file():
        parser.error('Specify the directory containing the imgtidy backend package')
    with tempfile.TemporaryDirectory(prefix='imgtidy-release-smoke-') as directory:
        root = Path(directory)
        token = secrets.token_hex(24)
        env = dict(os.environ, APPDATA=str(root / 'appdata'), IMGTIDY_DATA_ROOT=str(root / 'data'),
                   PYTHONPATH=str(backend), IMGTIDY_TOKEN=token, IMGTIDY_PORT='0',
                   HF_HOME=str(root / 'models'), TORCH_HOME=str(root / 'torch'), HF_HUB_OFFLINE='1',
                   PYTHONUNBUFFERED='1', PYTHONUTF8='1')
        env.pop('IMGTIDY_PARENT_PID', None)
        env.pop('IMGTIDY_SITE_PACKAGES', None)
        proc = subprocess.Popen([sys.executable, '-m', 'imgtidy.server'], cwd=root, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
        lines = queue.Queue()
        def read():
            for line in proc.stdout:
                lines.put(line.rstrip())
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            deadline = time.monotonic() + 120
            port = None
            while time.monotonic() < deadline:
                try:
                    line = lines.get(timeout=0.5)
                except queue.Empty:
                    if proc.poll() is not None:
                        raise RuntimeError('Backend exited before readiness')
                    continue
                print(line)
                if line.startswith('IMGTIDY_READY '):
                    port = int(line.split()[1]); break
            if port is None:
                raise RuntimeError('Backend did not start within 120 seconds')
            url = f'http://127.0.0.1:{port}/api/images/folders'
            def request(headers):
                return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10)
            for _ in range(40):
                try:
                    with request({'x-imgtidy-token':token}) as response:
                        assert json.load(response) == [], 'Temporary library should be empty'
                    break
                except urllib.error.HTTPError:
                    raise
                except (urllib.error.URLError, TimeoutError):
                    time.sleep(.25)
            else:
                raise RuntimeError('Backend did not answer')
            try:
                with request({}):
                    raise RuntimeError('Unauthenticated API request was accepted')
            except urllib.error.HTTPError as exc:
                if exc.code != 403:
                    raise
            print('PASS: live backend startup, isolated empty library and API authentication')
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait()
            reader.join(timeout=2)
            while not lines.empty():
                print(lines.get_nowait())
            proc.stdout.close()

if __name__ == '__main__':
    main()
