import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch
from imgtidy.bootstrap import cmd_engine_check
from imgtidy.diagnostics import ai_device_status

class EngineVerificationTests(unittest.TestCase):
    def fake(self, cuda=None, available=False, value=32.0):
        torch = MagicMock()
        torch.__version__ = 'test'
        torch.version.cuda = cuda
        torch.version.hip = None
        torch.cuda.is_available.return_value = available
        torch.cuda.get_device_name.return_value = 'Test GPU'
        x = torch.ones.return_value
        x.__matmul__.return_value.__getitem__.return_value = value
        x.half.return_value = x
        return torch

    def check(self, torch, mode):
        with patch.dict(sys.modules, {'torch':torch, 'torchvision':NS(__version__='test')}):
            return cmd_engine_check(NS(mode=mode))

    def test_cpu_only_rejected_for_gpu(self):
        t = self.fake()
        self.assertEqual(self.check(t, 'gpu'), 2)
        t.ones.assert_not_called()

    def test_cpu_mode_accepted(self):
        self.assertEqual(self.check(self.fake(), 'cpu'), 0)

    def test_gpu_mode_accepted(self):
        t = self.fake('12.8', True)
        self.assertEqual(self.check(t, 'gpu'), 0)
        t.cuda.synchronize.assert_called_once()
        t.ones.assert_called_once_with((32, 32), device='cuda')

    def test_cuda_build_without_device_rejected(self):
        self.assertEqual(self.check(self.fake('12.8'), 'gpu'), 2)

    def test_bad_gpu_computation_rejected(self):
        self.assertEqual(self.check(self.fake('12.8', True, 31.0), 'gpu'), 3)

    def test_cuda_build_rejected_for_cpu(self):
        self.assertEqual(self.check(self.fake('12.8', True), 'cpu'), 2)

    def test_device_status_distinguishes_loaded_models(self):
        with patch.dict(sys.modules, {'torch':self.fake('12.8', True)}):
            d = ai_device_status({'openclip':'cpu'})
        self.assertEqual(d['device'], 'cuda')
        self.assertEqual(d['loaded'], {'openclip':'cpu'})

    def test_device_status_cpu(self):
        with patch.dict(sys.modules, {'torch':self.fake()}):
            self.assertEqual(ai_device_status()['device'], 'cpu')
