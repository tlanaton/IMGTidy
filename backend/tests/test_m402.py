import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from imgtidy.bootstrap import cmd_torch_constraints

class TorchConstraintsTests(unittest.TestCase):
    def test_cuda_versions_retained_and_change_detected(self):
        versions = {'torch':'2.11.0+cu128', 'torchvision':'0.26.0+cu128'}
        with tempfile.TemporaryDirectory() as d, patch('importlib.metadata.version', side_effect=versions.__getitem__):
            p = Path(d)/'constraints.txt'
            self.assertEqual(cmd_torch_constraints(SimpleNamespace(path=p,verify=False)),0)
            self.assertEqual(p.read_text(), 'torch==2.11.0+cu128\ntorchvision==0.26.0+cu128\n')
            self.assertEqual(cmd_torch_constraints(SimpleNamespace(path=p,verify=True)),0)
            versions['torch']='2.11.0+cpu'
            self.assertEqual(cmd_torch_constraints(SimpleNamespace(path=p,verify=True)),1)
