import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from contextlib import nullcontext
import numpy as np
from PIL import Image
from imgtidy import person_detection as pd, image_library, sorting, server

class PersonTests(unittest.TestCase):
    def test_resolution(self):
        f=sorting.resolution_adjustment
        self.assertEqual(f(1920,1080,'720'),0)
        self.assertEqual(f(240,320,'ignore'),0)
        self.assertEqual(f(None,320,'720'),0)
        self.assertEqual(f(240,320,'720'),f(320,240,'720'))
        self.assertLess(f(240,320,'720'),f(640,480,'720'))
        self.assertLess(f(640,480,'1080'),f(640,480,'720'))

    def test_measurement(self):
        output={'boxes':[[0,0,100,100],[0,0,10,10],[-5,0,80,100],[0,0,100,100]],'scores':[.99,.9,.8,.2],'labels':[2,1,1,1]}
        conf,area=pd.measure(output,100,100)
        self.assertAlmostEqual(conf,.8);self.assertAlmostEqual(area,.8)
        self.assertEqual(pd.measure({'boxes':[],'scores':[],'labels':[]},100,100),(0.,0.))
        self.assertEqual(pd.adjustment(0,0,'close'),0)
        self.assertLess(pd.adjustment(.9,.01,'prominent'),0)
        self.assertGreater(pd.adjustment(.9,.8,'prominent'),0)
        self.assertGreater(pd.adjustment(.9,.2,'any'),pd.adjustment(.9,.2,'close'))
    def test_cache_scope_retry_invalidation_rank(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'lib'; src=Path(tmp)/'src';src.mkdir()
            for i,c in enumerate(('red','green','blue')):Image.new('RGB',(32,32),c).save(src/f'{i}.png')
            conn=image_library.connect_image_db(root/'images.db');self.addCleanup(conn.close)
            folder=image_library.add_image_folder(conn,src);image_library.scan_image_folder(conn,folder)
            ids=[r[0] for r in conn.execute('SELECT id FROM images ORDER BY id')]
            for i in ids:
                image_library.index_image(conn,i,root/'thumbnails')
                conn.execute('INSERT INTO image_embeddings VALUES(?,?,?,?,?,?)',(i,'openclip','fp',2,np.array([0,1],np.float16).tobytes(),0))
            conn.commit()
            with patch.object(server,'image_library_root',return_value=root),patch.object(server,'image_job',None),patch.object(server,'image_ai_job',None),patch.object(server,'B',Mock(models=Mock(lock=nullcontext()))),patch.object(pd,'detect',side_effect=lambda images: ([(.9,.8),(.9,.01),(0,0)][:len(images)],'cpu')) as detect:
                self.assertTrue(server.images_sorting_person_batch({'folder_ids':[]})['done'])
                result=server.images_sorting_person_batch({'folder_ids':[folder]});self.assertEqual(result['processed'],3)
                self.assertTrue(server.images_sorting_person_batch({'folder_ids':[folder]})['done']);self.assertEqual(detect.call_count,1)
                queries=[('openclip','fp',np.array([1.,0.]))]
                self.assertEqual([x[0] for x in sorting.rank(conn,queries)],ids)
                self.assertEqual([x[0] for x in sorting.rank(conn,queries,person_framing='prominent')],[ids[1],ids[2],ids[0]])
                conn.execute('UPDATE images SET width=1920,height=1080 WHERE id=?',(ids[1],));conn.commit()
                self.assertEqual([x[0] for x in sorting.rank(conn,queries,resolution='720')],[ids[0],ids[2],ids[1]])
                conn.execute('UPDATE images SET sha256=? WHERE id=?',('a'*64,ids[0]));conn.commit()
                path=Path(conn.execute('SELECT thumbnail FROM images WHERE id=?',(ids[0],)).fetchone()[0]);data=path.read_bytes();path.unlink()
                result=server.images_sorting_person_batch({'folder_ids':[folder]});self.assertEqual(result['failed'],1);self.assertEqual(detect.call_count,1)
                self.assertTrue(server.images_sorting_person_batch({'folder_ids':[folder],'cursor':result['cursor']})['done'])
                path.write_bytes(data);self.assertEqual(server.images_sorting_person_batch({'folder_ids':[folder]})['processed'],1);self.assertEqual(detect.call_count,2)
                conn.execute('DELETE FROM images WHERE id=?',(ids[0],));conn.commit();self.assertEqual(conn.execute('SELECT COUNT(*) FROM person_measurements').fetchone()[0],2)
            conn.close()
