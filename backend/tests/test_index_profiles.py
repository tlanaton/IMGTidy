import tempfile, time, unittest
from pathlib import Path
from threading import RLock, Thread
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from PIL import Image
from imgtidy import server, image_library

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
            with patch.object(server,'B',backend),patch.object(server,'image_library_root',return_value=root):
                job=server.ImageIndexJob([fid],profile='maximum');job.run();self.assertEqual(sizes,[4,1]);self.assertEqual(job.snapshot()['done'],10);self.assertEqual(job.snapshot()['errors'],0);self.assertEqual(job.snapshot()['image_total'],5);self.assertEqual(job.snapshot()['image_done'],5)
                conn=image_library.connect_image_db(root/'images.db');self.assertEqual(conn.execute('SELECT COUNT(*) FROM images WHERE thumbnail IS NOT NULL').fetchone()[0],5);conn.close()
                job=server.ImageIndexJob([fid],profile='background',low_priority=False);job.run();self.assertEqual(sizes,[4,1]);self.assertEqual(job.snapshot()['done'],0);self.assertEqual(job.snapshot()['skipped_folders'],1)
                Image.new('RGB',(60,80)).save(source/'new.png')
                job=server.ImageIndexJob([fid],profile='maximum');job.run();self.assertEqual(sizes,[4,1,1]);self.assertEqual(job.snapshot()['image_total'],1)
    def test_editor_auto_pause(self):
        import psutil
        job=server.ImageIndexJob(pause_editors=True)
        with patch.object(psutil,'process_iter',return_value=[SimpleNamespace(info={'name':'Resolve.exe'})]):
            t=Thread(target=job.checkpoint);t.start();time.sleep(.3);self.assertIn('Resolve.exe',job.snapshot()['pause_reason']);job.stop();t.join(2);self.assertFalse(t.is_alive())
