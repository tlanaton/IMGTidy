import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from imgtidy import server

class FolderImportTests(unittest.TestCase):
    def test_children_and_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); library=root/'library'; parent=root/'collection'
            (parent/'A'/'nested').mkdir(parents=True); (parent/'B').mkdir()
            (parent/'loose.jpg').write_bytes(b'original')
            with patch.object(server,'image_library_root',return_value=library):
                r=server.images_folders_add({'parent':str(parent)})
                self.assertEqual(len(r['added']),2)
                self.assertEqual({Path(f['path']).name for f in r['folders']},{'A','B'})
                r=server.images_folders_add({'parent':str(parent)})
                self.assertEqual(r['added'],[]);self.assertEqual(r['skipped'],2)
                r=server.images_folders_add({'paths':[str(parent)]})
                self.assertEqual(len(r['added']),1)
                self.assertEqual((parent/'loose.jpg').read_bytes(),b'original')
    def test_measure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'thumbnails').mkdir(); (root/'thumbnails'/'a.webp').write_bytes(b'1234');(root/'images.db').write_bytes(b'12345')
            with patch.object(server,'image_library_root',return_value=root):
                self.assertEqual(server.images_storage_measure(),{'thumbnail_count':1,'thumbnail_bytes':4,'database_bytes':5})
