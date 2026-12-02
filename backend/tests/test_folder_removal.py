import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from PIL import Image
from imgtidy import server, image_library

class FolderRemoval(unittest.TestCase):
    def test_remove_restore_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); root=base/'library'; source=base/'photos'; source.mkdir()
            original=source/'a.png'; Image.new('RGB',(20,20),'red').save(original)
            before=original.read_bytes()
            other=base/'other'; other.mkdir(); Image.new('RGB',(20,20),'red').save(other/'b.png')
            with patch.object(server,'image_library_root',return_value=root), patch.object(server,'image_job',None), patch.object(server,'image_ai_job',None):
                fid,other_id=server.images_folders_add({'paths':[str(source),str(other)]})['added']
                server.images_folders_scan({})
                c=image_library.connect_image_db(root/'images.db')
                iid=c.execute('SELECT id FROM images WHERE folder_id=?',(fid,)).fetchone()[0]
                for row in c.execute('SELECT id FROM images').fetchall(): image_library.index_image(c,row[0],root/'thumbnails')
                c.execute("INSERT INTO image_embeddings VALUES (?, ?, ?, ?, ?, ?)",(iid,"test","test",2,b"\x00\x3c\x00\x00",0)); c.commit()
                thumb=Path(c.execute('SELECT thumbnail FROM images WHERE id=?',(iid,)).fetchone()[0]); c.close()
                with patch.object(server,'image_job',Mock(is_alive=lambda:True)):
                    with self.assertRaises(server.ConfigError): server.images_folders_remove({'folder_id':fid})
                self.assertEqual(server.images_folders_remove({'folder_id':fid})['hidden_images'],1)
                self.assertEqual([f['id'] for f in server.images_folders()],[other_id])
                self.assertEqual(server.images_state()['images'],1)
                self.assertEqual(server.images_list()['total'],1)
                self.assertEqual(server.images_duplicates({"mode":"exact"})["groups"],[])
                self.assertEqual(len(server.images_folders_scan({})['results']),1)
                with self.assertRaises(LookupError): server.images_folders_scan({'folder_ids':[fid]})
                self.assertTrue(thumb.exists()); self.assertEqual(original.read_bytes(),before)
                self.assertEqual(server.images_folders_add({'paths':[str(source)]})['added'],[fid])
                server.images_folders_scan({'folder_ids':[fid]})
                self.assertEqual(server.images_list()['total'],2)
                server.images_folders_remove({'folder_id':fid})
                self.assertEqual(server.images_cleanup()['removed'],1)
                self.assertFalse(thumb.exists()); self.assertEqual(original.read_bytes(),before)
                c=image_library.connect_image_db(root/"images.db"); self.assertEqual(c.execute("SELECT COUNT(*) FROM image_embeddings WHERE image_id=?",(iid,)).fetchone()[0],0); c.close()
                self.assertEqual(server.images_list()['total'],1)
                self.assertEqual(server.images_folders_add({'paths':[str(source)]})['added'],[fid])
                self.assertEqual(server.images_folders_scan({'folder_ids':[fid]})['results'][0]['added'],1)

    def test_migrate_existing_folders(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'images.db'; c=sqlite3.connect(db)
            c.execute('CREATE TABLE image_folders (id INTEGER PRIMARY KEY,path TEXT NOT NULL UNIQUE COLLATE NOCASE,name TEXT NOT NULL,added_at REAL NOT NULL,last_scan_at REAL,online INTEGER NOT NULL DEFAULT 1)')
            c.execute("INSERT INTO image_folders (path,name,added_at) VALUES ('test','test',0)"); c.commit(); c.close()
            c=image_library.connect_image_db(db)
            self.assertEqual(c.execute('SELECT removed FROM image_folders').fetchone()[0],0); c.close()
