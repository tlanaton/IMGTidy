import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from contextlib import nullcontext
from PIL import Image
from imgtidy import image_library as lib, server, person_detection as pd

class AutomaticMaintenanceTests(unittest.TestCase):
    def test_opt_in_after_full_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'data'; photos=Path(tmp)/'photos'; photos.mkdir()
            source=photos/'a.png'; Image.new('RGB',(100,150),'blue').save(source)
            original=source.read_bytes()
            c=lib.connect_image_db(root/'images.db'); fid=lib.add_image_folder(c,photos); c.close()
            with patch.object(server,'B',SimpleNamespace(settings={},models=SimpleNamespace(lock=nullcontext()),log=lambda msg:None)),patch.object(pd,'detect',side_effect=lambda images: ([(0.,0.)]*len(images),'cpu')),patch.object(server,'image_library_root',return_value=root),patch.object(server,'image_ai_job',None),patch.object(server,'image_job',None):
                job=server.ImageIndexJob([fid],low_priority=False); job.run()
                self.assertNotIn('cache_trim',job.snapshot())
                c=lib.connect_image_db(root/'images.db'); row=dict(c.execute('SELECT * FROM images').fetchone()); c.close()
                path=Path(row['thumbnail']); self.assertTrue(path.exists())
                job=server.ImageIndexJob([fid],max_images=1,low_priority=False,cache_limit_bytes=0); job.run()
                self.assertTrue(path.exists()); self.assertNotIn('cache_trim',job.snapshot())
                job=server.ImageIndexJob([fid],low_priority=False,cache_limit_bytes=0); job.run()
                self.assertEqual(job.snapshot()['cache_trim']['removed'],1)
                self.assertFalse(path.exists()); self.assertEqual(source.read_bytes(),original)
                server.images_thumbnail(row['id']); self.assertTrue(path.exists())
                c=lib.connect_image_db(root/'images.db'); self.assertEqual(dict(c.execute('SELECT * FROM images').fetchone()),row); c.close()
