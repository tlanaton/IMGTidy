import tempfile, time, unittest
from pathlib import Path
from threading import RLock, Thread
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from PIL import Image
from imgtidy import server, image_library, person_detection as pd

class IndexProfiles(unittest.TestCase):
    def test_pause_resume_stop(self):
        job=server.ImageIndexJob()
        self.assertEqual(job.batch_size,1)
        job.set_paused(True)
        out=[]
        t=Thread(target=lambda:out.append(job.checkpoint()));t.start()
        time.sleep(.3);self.assertTrue(job.snapshot()['paused'])
        job.set_paused(False);t.join(2);self.assertEqual(out,[True])
        job.set_paused(True);t=Thread(target=lambda:out.append(job.checkpoint()));t.start()
        job.stop();t.join(2);self.assertEqual(out,[True,False])
    def test_batches_and_resume_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/'photos';source.mkdir()
            for n in range(5): Image.new('RGB',(60,80),(n,0,0)).save(source/f'{n}.png')
            conn=image_library.connect_image_db(root/'images.db');fid=image_library.add_image_folder(conn,source);conn.close()
            sizes=[]
            def encode(images):
                sizes.append(len(images));return np.ones((len(images),2),dtype=np.float32)
            fake=SimpleNamespace(fingerprint='open_clip:test:test',encode_images=encode)
            backend=SimpleNamespace(settings={'models':{'test':{'backend':'open_clip','enabled':True,'model_name':'test','pretrained':'test'}}},models=SimpleNamespace(lock=RLock(),embedder=lambda k:fake),log=lambda msg:None)
            with patch.object(server,'B',backend),patch.object(server,'image_library_root',return_value=root),patch.object(pd,'detect',side_effect=lambda images: ([(.9,.5)]*len(images),'cpu')) as detector:
                job=server.ImageIndexJob([fid],profile='maximum');job.run();self.assertEqual(sizes,[4,1]);self.assertEqual(job.snapshot()['done'],15);self.assertEqual(job.snapshot()['errors'],0);self.assertEqual(job.snapshot()['image_total'],5);self.assertEqual(job.snapshot()['image_done'],5)
                conn=image_library.connect_image_db(root/'images.db');self.assertEqual(conn.execute('SELECT COUNT(*) FROM images WHERE thumbnail IS NOT NULL').fetchone()[0],5);conn.close()
                job=server.ImageIndexJob([fid],profile='background',low_priority=False);job.run();self.assertEqual(sizes,[4,1]);self.assertEqual(job.snapshot()['done'],0);self.assertEqual(job.snapshot()['skipped_folders'],1)
                self.assertEqual(detector.call_count,1)
                conn=image_library.connect_image_db(root/'images.db');conn.execute('DELETE FROM person_measurements');conn.commit();before=[tuple(r) for r in conn.execute('SELECT * FROM image_embeddings ORDER BY image_id')];conn.close()
                with patch.object(image_library,'index_image',side_effect=AssertionError('Unexpected metadata work')):
                    job=server.ImageIndexJob([fid],profile='maximum');job.run()
                self.assertEqual(job.snapshot()['done'],5);self.assertEqual(job.snapshot()['errors'],0);self.assertEqual(sizes,[4,1]);self.assertEqual(detector.call_count,2)
                conn=image_library.connect_image_db(root/'images.db');self.assertEqual(before,[tuple(r) for r in conn.execute('SELECT * FROM image_embeddings ORDER BY image_id')]);self.assertEqual(conn.execute('SELECT COUNT(*) FROM person_measurements').fetchone()[0],5);conn.close()
                Image.new('RGB',(60,80)).save(source/'new.png')
                job=server.ImageIndexJob([fid],profile='maximum');job.run();self.assertEqual(sizes,[4,1,1]);self.assertEqual(job.snapshot()['image_total'],1)
    def test_person_backfill_stop_resume_trimmed_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'lib'; source=Path(tmp)/'photos';source.mkdir()
            for n in range(10): Image.new('RGB',(60,80),(n,0,0)).save(source/f'{n}.png')
            c=image_library.connect_image_db(root/'images.db');fid=image_library.add_image_folder(c,source);image_library.scan_image_folder(c,fid)
            ids=[r[0] for r in c.execute('SELECT id FROM images ORDER BY id')]
            for iid in ids:image_library.index_image(c,iid,root/'thumbnails')
            missing=Path(c.execute('SELECT thumbnail FROM images WHERE id=?',(ids[0],)).fetchone()[0]);missing.unlink()
            # Even already-reviewed images must be measured, so future undo is supported.
            sha=c.execute('SELECT sha256 FROM images WHERE id=?',(ids[0],)).fetchone()[0]
            c.execute('INSERT INTO sorting_decisions VALUES(?,?,?)',(sha,'keep',0));c.commit();c.close()
            backend=SimpleNamespace(settings={},models=SimpleNamespace(lock=RLock()),log=lambda msg:None)
            job=server.ImageIndexJob([fid],profile='background')
            def detect(images):
                job.stop();return [(0.,0.)]*len(images),'cpu'
            with patch.object(server,'B',backend),patch.object(server,'image_library_root',return_value=root),patch.object(pd,'detect',side_effect=detect):
                job.run()
            self.assertEqual(job.snapshot()['step'],'Stopped');self.assertEqual(job.snapshot()['done'],8)
            c=image_library.connect_image_db(root/'images.db');self.assertEqual(c.execute('SELECT COUNT(*) FROM person_measurements').fetchone()[0],8);c.close()
            self.assertFalse(missing.exists())
            with patch.object(server,'B',backend),patch.object(server,'image_library_root',return_value=root),patch.object(pd,'detect',side_effect=lambda images: ([(0.,0.)]*len(images),'cpu')) as detector:
                job=server.ImageIndexJob([fid],profile='maximum');job.run();self.assertEqual(job.snapshot()['done'],2);self.assertEqual(len(detector.call_args.args[0]),2)
            c=image_library.connect_image_db(root/'images.db');self.assertEqual(c.execute('SELECT COUNT(*) FROM person_measurements').fetchone()[0],10);c.close()

    def test_editor_auto_pause(self):
        import psutil
        job=server.ImageIndexJob(pause_editors=True)
        with patch.object(psutil,'process_iter',return_value=[SimpleNamespace(info={'name':'Resolve.exe'})]):
            t=Thread(target=job.checkpoint);t.start();time.sleep(.3);self.assertIn('Resolve.exe',job.snapshot()['pause_reason']);job.stop();t.join(2);self.assertFalse(t.is_alive())
