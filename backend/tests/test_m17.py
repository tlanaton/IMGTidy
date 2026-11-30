import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from imgtidy import image_library as lib, server

class PreviewRepairTests(unittest.TestCase):
    def test_repair_preserves_index(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); photos=root/'photos'; photos.mkdir(); source=photos/'a.png'
            Image.new('RGB',(900,600),'red').save(source)
            original=source.read_bytes()
            conn=lib.connect_image_db(root/'images.db')
            fid=lib.add_image_folder(conn,photos); lib.scan_image_folder(conn,fid)
            iid=conn.execute('SELECT id FROM images').fetchone()[0]
            result=lib.index_image(conn,iid,root/'thumbnails')
            before=dict(conn.execute('SELECT * FROM images').fetchone()); conn.close()
            target=Path(result['thumbnail']); target.unlink()
            with patch.object(server,'image_library_root',return_value=root), patch.object(server,'image_job',None):
                server.images_thumbnail(iid)
                self.assertTrue(target.is_file())
                with Image.open(target) as im: self.assertEqual(im.size,(400,267))
                conn=lib.connect_image_db(root/'images.db'); self.assertEqual(dict(conn.execute('SELECT * FROM images').fetchone()),before); conn.close()
                self.assertEqual(source.read_bytes(),original)
                target.unlink(); source.write_bytes(b'changed')
                with self.assertRaises(LookupError): server.images_thumbnail(iid)
                self.assertFalse(target.exists())
