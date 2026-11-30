import tempfile, unittest
from pathlib import Path
from unittest.mock import patch, Mock
from PIL import Image
from imgtidy import server, image_library

class DeleteSafety(unittest.TestCase):
    def test_changed_file_and_untrusted_thumbnail(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); root=base/'library'; source=base/'photos'; source.mkdir()
            a=source/'a.png'; b=source/'b.png'
            Image.new('RGB',(20,20),'red').save(a); Image.new('RGB',(20,20),'blue').save(b)
            c=image_library.connect_image_db(root/'images.db')
            fid=image_library.add_image_folder(c,source); image_library.scan_image_folder(c,fid)
            ids={r['filename']:r['id'] for r in c.execute('SELECT id,filename FROM images')}
            for i in ids.values(): image_library.index_image(c,i,root/'thumbnails')
            c.execute('UPDATE images SET thumbnail=? WHERE id=?',(str(b),ids['a.png'])); c.commit(); c.close()
            with patch.object(server,'image_library_root',return_value=root), patch.object(server,'image_job',None), patch.object(server,'image_ai_job',None), patch('send2trash.send2trash',side_effect=lambda p: Path(p).unlink()) as trash:
                result=server.images_delete({'ids':[ids['a.png']]})
                self.assertEqual(result['moved_to_recycle_bin'],[ids['a.png']]); self.assertTrue(b.exists())
                b.write_bytes(b'changed')
                result=server.images_delete({'ids':[ids['b.png']]})
                self.assertEqual(result['moved_to_recycle_bin'],[]); self.assertTrue(result['failures']); self.assertEqual(trash.call_count,1)
                with patch.object(server,'image_job',Mock(is_alive=lambda:True)):
                    with self.assertRaises(server.ConfigError): server.images_delete({'ids':[ids['b.png']]})
