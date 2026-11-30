import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('verify_release', Path(__file__).with_name('verify-release-artifact.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.exe = Path(self.temp.name) / 'IMGTidy-Setup-0.4.8.exe'
        self.exe.write_bytes(b'MZtest fixture')
        self.sidecar = self.exe.with_suffix('.exe.sha256')
        self.digest = hashlib.sha256(self.exe.read_bytes()).hexdigest()
        self.sidecar.write_text(f'{self.digest}  {self.exe.name}\n', encoding='ascii')
    def test_match(self):
        self.assertEqual(module.verify(self.exe), self.digest)
    def test_tampered(self):
        self.exe.write_bytes(b'MZchanged')
        with self.assertRaises(ValueError): module.verify(self.exe)
    def test_wrong_name(self):
        self.sidecar.write_text(f'{self.digest}  other.exe\n')
        with self.assertRaises(ValueError): module.verify(self.exe)
    def test_missing(self):
        self.sidecar.unlink()
        with self.assertRaises(OSError): module.verify(self.exe)
    def test_bad_header(self):
        self.exe.write_bytes(b'not exe')
        self.sidecar.write_text(f'{hashlib.sha256(self.exe.read_bytes()).hexdigest()}  {self.exe.name}\n')
        with self.assertRaises(ValueError): module.verify(self.exe)

if __name__ == '__main__': unittest.main()
