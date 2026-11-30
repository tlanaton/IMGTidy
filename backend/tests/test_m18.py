import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from imgtidy import image_library as lib, server

class CacheTrimTests(unittest.TestCase):
    def test_trim_and_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'data'; photos=Path(tmp)/'photos'; photos.mkdir()
            source=photos/'a.png'; Image.new('RGB',(500,600),'blue').save(source)
            original=source.read_bytes()
            c=lib.connect_image_db(root/'images.db'); fid=lib.add_image_folder(c,photos); lib.scan_image_folder(c,fid)
            iid=c.execute('SELECT id FROM images').fetchone()[0]
            path=Path(lib.index_image(c,iid,root/'thumbnails')['thumbnail'])
            before=dict(c.execute('SELECT * FROM images').fetchone())
            unknown=root/'thumbnails'/'keep.txt'; unknown.write_text('unrecognised')
            r=lib.trim_preview_cache(c,root,0)
            self.assertEqual(r['removed'],1); self.assertFalse(r['target_met']); self.assertTrue(unknown.exists())
            self.assertFalse(path.exists()); self.assertEqual(source.read_bytes(),original)
            self.assertEqual(dict(c.execute('SELECT * FROM images').fetchone()),before)
            with patch.object(server,'image_library_root',return_value=root),patch.object(server,'image_job',None): server.images_thumbnail(iid)
            self.assertTrue(path.exists()); source.write_bytes(b'changed')
            r=lib.trim_preview_cache(c,root,0); self.assertEqual(r['removed'],0); self.assertTrue(path.exists())
            lib.add_image_folder(c,root)
            with self.assertRaises(ValueError): lib.trim_preview_cache(c,root,0)
            self.assertTrue(path.exists()); c.close()
