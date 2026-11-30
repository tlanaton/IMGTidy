"""Regression tests: full-library pagination and bounded top-K retrieval."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from threading import RLock
from unittest.mock import patch
import numpy as np
from fastapi.testclient import TestClient
from imgtidy import server, image_library

class LargeLibraryTests(unittest.TestCase):
    def test_pages_and_ranking(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server,'image_library_root',return_value=Path(tmp)):
            conn=image_library.connect_image_db(Path(tmp)/'images.db')
            for folder in (1,2):
                conn.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(?,?,?,0)',(folder,str(Path(tmp)/str(folder)),str(folder)))
            n=20200
            conn.executemany('INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,thumbnail,used,dominant_rgb) VALUES(?,?,?,?,?,?,?,?,?,?,?)',((i,1+(i%2),f'{i:06}.jpg','.jpg',i,i,20,30,'cached.webp',i%10==0,'255,0,0') for i in range(1,n+1)))
            conn.executemany('INSERT INTO image_embeddings(image_id,model_key,fingerprint,dim,vector,created_at) VALUES(?,?,?,?,?,0)',((i,'test','test-fp',2,np.array([i/8192,0],dtype=np.float16).tobytes()) for i in range(1,n+1)))
            conn.commit();conn.close()
            client=TestClient(server.app);h={'x-imgtidy-token':server.TOKEN}
            def get(path):
                r=client.get('/api/images'+path,headers=h);self.assertEqual(r.status_code,200,r.text);return r.json()
            def post(path,**body):
                r=client.post('/api/images/'+path,json=body,headers=h);self.assertEqual(r.status_code,200,r.text);return r.json()
            p=get('?offset=5000&limit=120');self.assertEqual(p['total'],n);self.assertEqual(p['items'][0]['id'],5001);self.assertEqual(len(p['items']),120)
            p=get('?offset=5100&limit=120');self.assertEqual(len(p['items']),120)
            p=get('?offset=0&limit=2000');self.assertEqual(len(p['items']),2000);self.assertEqual(p['items'][-1]['id'],2000)
            p=get('?offset=2000&limit=2000');self.assertEqual(len(p['items']),2000);self.assertEqual(p['items'][0]['id'],2001)
            p=get('?limit=3000');self.assertEqual(p['limit'],2000);self.assertEqual(len(p['items']),2000)
            p=get('?folder_ids=1&hide_used=true&sort=modified&desc=true&limit=3');self.assertEqual(p['total'],8080);self.assertEqual([x['id'] for x in p['items']],[20198,20196,20194])
            p=post('color-search',color='#ff0000',limit=20000);self.assertEqual(p['indexed'],n);self.assertEqual(len(p['items']),20000);self.assertEqual(p['items'][0]['id'],1)
            fake=SimpleNamespace(fingerprint='test-fp',encode_queries=lambda q:np.array([[1,0]],dtype=np.float32))
            with patch.object(server,'B',SimpleNamespace(settings={'default_model':'test'},models=SimpleNamespace(embedder=lambda k:fake,lock=RLock()))):
                r=post('ai/search',query='red',limit=20000);self.assertEqual(r['indexed'],n);self.assertEqual(len(r['items']),20000);self.assertGreater(r['items'][0]['id'],20180)
                r=post('ai/search',query='red',least_similar=True,limit=3);self.assertEqual([x['id'] for x in r['items']],[1,2,3])
                r=get('/ai/similar/1?model_key=test&limit=20000');self.assertEqual(r['indexed'],n-1);self.assertEqual(len(r['items']),20000);self.assertNotIn(1,[x['id'] for x in r['items']])
