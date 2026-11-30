import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('stage', Path(__file__).with_name('prepare-public-release.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class StageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root/'app').mkdir()
        (self.root/'app/package.json').write_text(json.dumps({'version':'0.4.8'}))
        (self.root/'dist').mkdir()
        self.exe = self.root/'dist/IMGTidy-Setup-0.4.8.exe'
        self.exe.write_bytes(b'MZ synthetic test only')
        self.hash = hashlib.sha256(self.exe.read_bytes()).hexdigest()
        self.exe.with_name(self.exe.name+'.sha256').write_text(f'{self.hash}  {self.exe.name}\n')
        for name in ('LICENSE','THIRD_PARTY_NOTICES.md'):
            (self.root/name).write_text('test')
        self.out = self.root/'out'
    def test_stage(self):
        self.assertEqual(mod.stage(self.root,self.out),self.hash)
        self.assertEqual(len(list(self.out.iterdir())),4)
    def test_corrupt(self):
        self.exe.write_bytes(b'MZ modified')
        with self.assertRaises(ValueError): mod.stage(self.root,self.out)
        self.assertFalse(self.out.exists())
    def test_existing(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError): mod.stage(self.root,self.out)
    def test_missing_notice(self):
        (self.root/'LICENSE').unlink()
        with self.assertRaises(ValueError): mod.stage(self.root,self.out)
        self.assertFalse(self.out.exists())

if __name__ == '__main__': unittest.main()
