import unittest
from unittest.mock import patch
from imgtidy.config import DEFAULTS, ConfigError
from imgtidy.models import validate_model_source, load_embedder
from imgtidy.bootstrap import download_siglip2, download_openclip

class ModelSourceTests(unittest.TestCase):
    def test_builtin_sources(self):
        for cfg in DEFAULTS['models'].values():
            validate_model_source(cfg)
    def test_untrusted_sources_rejected_before_loading(self):
        for cfg, download in [({'backend':'transformers','model_id':'other/model'},download_siglip2),
                              ({'backend':'open_clip','model_name':'ViT-L-14','pretrained':'C:/unknown.pt'},download_openclip)]:
            with patch('imgtidy.models._torch') as torch:
                with self.assertRaises(ConfigError): load_embedder('test',cfg)
                torch.assert_not_called()
            with self.assertRaises(ConfigError): download(cfg)
