import unittest, tempfile
from pathlib import Path
from imgtidy import image_library
try:
    import resvg_py
except (ImportError,OSError):
    resvg_py=None

@unittest.skipUnless(resvg_py, 'Optional resvg_py unavailable')
class SvgTests(unittest.TestCase):
    def test_simple_and_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.svg'
            p.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="4000" height="2000"><rect width="4000" height="2000" fill="red"/></svg>')
            with image_library.open_image(p) as im:
                self.assertEqual(im.size,(2048,1024)); self.assertEqual(im.getpixel((10,10)),(255,0,0,255))
            for content in ['<image href="file:///etc/passwd"/>','<rect fill="url(http://example.com/a)"/>','<script>bad</script>','<style>rect { fill: red }</style>']:
                p.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'+content+'</svg>')
                with self.assertRaises(ValueError):
                    with image_library.open_image(p): pass

class SvgValidationTests(unittest.TestCase):
    def test_reject_before_renderer_import(self):
        from imgtidy.svg_decode import rasterize
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'bad.svg'
            for body in ['<script/>','<image href="https://example.com/a"/>','<rect fill="url(https://example.com/a)"/>','<style/>']:
                p.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'+body+'</svg>')
                with self.assertRaises(ValueError): rasterize(p)
