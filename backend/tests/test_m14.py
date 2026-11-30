"""Colour coverage, lazy migration and thumbnail options."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient
from imgtidy import image_library, server

class M14Tests(unittest.TestCase):
    def test_palette_coverage_and_transparency(self):
        mix = Image.new('RGB', (48, 48), 'blue')
        mix.paste('red', (0, 0, 24, 48))
        target=(255,0,0)
        score=lambda im: image_library.palette_score(image_library.color_palette(im), target)
        self.assertGreater(score(mix), score(Image.new('RGB',(48,48),(128,0,128))))
        self.assertGreater(score(Image.new('RGB',(48,48),'red')),score(mix))
        transparent=Image.new('RGBA',(48,48),(255,0,0,0))
        self.assertEqual(score(transparent),0)
    def test_lazy_migration_and_thumbnail_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); photos=root/'photos';photos.mkdir()
            mix=Image.new('RGB',(600,400),'blue');mix.paste('red',(0,0,300,400));mix.save(photos/'mix.png')
            Image.new('RGB',(600,400),(128,0,128)).save(photos/'purple.png')
            conn=image_library.connect_image_db(root/'images.db')
            fid=image_library.add_image_folder(conn,photos);image_library.scan_image_folder(conn,fid)
            ids={r['filename']:r['id'] for r in conn.execute('SELECT id,filename FROM images')}
            for iid in ids.values():
                result=image_library.index_image(conn,iid,root/'thumbnails',200,50)
                with Image.open(result['thumbnail']) as im: self.assertEqual(max(im.size),200)
            conn.execute('UPDATE images SET color_palette=NULL');conn.commit();conn.close()
            with patch.object(server,'image_library_root',return_value=root):
                client=TestClient(server.app)
                for color in ['#ff0000','#0000ff']:
                    res=client.post('/api/images/color-search',json={'color':color,'folder_ids':[fid]},headers={'x-imgtidy-token':server.TOKEN})
                    self.assertEqual(res.status_code,200,res.text)
                    self.assertEqual(res.json()['items'][0]['id'],ids['mix.png'])
            conn=image_library.connect_image_db(root/'images.db')
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM images WHERE color_palette IS NOT NULL').fetchone()[0],2)
            conn.close()
    def test_profile_thumbnail_options(self):
        job=server.ImageIndexJob(thumbnail_size=600,thumbnail_quality=90)
        self.assertEqual((job.thumbnail_size,job.thumbnail_quality),(600,90))
