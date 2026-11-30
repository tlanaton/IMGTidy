import unittest
from unittest.mock import patch
from types import SimpleNamespace
from imgtidy.models import _as_tensor, Embedder
from imgtidy.config import ConfigError

class FeatureOutputTests(unittest.TestCase):
    def test_tensor_and_pooled(self):
        import torch
        x = torch.tensor([[1.,2.]])
        self.assertIs(_as_tensor(x), x)
        self.assertIs(_as_tensor(SimpleNamespace(pooler_output=x)), x)
    def test_no_implicit_token_sequence(self):
        import torch
        with self.assertRaises(ConfigError): _as_tensor((torch.zeros(1,3,2),))
        with self.assertRaises(ConfigError): Embedder()._finish(torch.zeros(1,3,2))
