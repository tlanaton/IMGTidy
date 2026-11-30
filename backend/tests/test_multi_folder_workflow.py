import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from threading import RLock
from unittest.mock import patch

import numpy as np
from PIL import Image
from fastapi.testclient import TestClient
from imgtidy import server, image_library

class MultiFolderWorkflowTests(unittest.TestCase):
    def test_scope_and_bulk_group_exclusions(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server,'image_library_root',return_value=Path(tmp)):
            root=Path(tmp)
            thumb=root/'sample.png';Image.new('RGB',(20,30),'red').save(thumb)
            conn=image_library.connect_image_db(root/'images.db')
            for f in (1,2,3):
                conn.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(?,?,?,0)',(f,str(root/str(f)),str(f)))
            for i,f,h in ((1,1,'a'),(2,1,'a'),(3,2,'a'),(4,2,'b'),(5,3,'b'),(6,3,'a')):
                conn.execute('INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,sha256,ahash,thumbnail,dominant_rgb) VALUES(?,?,?,?,100,0,20,30,?,?,?,?)',(i,f,f'{i}.png','.png',h,'0'*16,str(thumb),'255,0,0'))
                conn.execute('INSERT INTO image_embeddings(image_id,model_key,fingerprint,dim,vector,created_at) VALUES(?,?,?,?,?,0)',(i,'test','test-fp',2,np.array([1,0],dtype=np.float16).tobytes()))
            conn.commit();conn.close()
            client=TestClient(server.app);headers={'x-imgtidy-token':server.TOKEN}
            def post(path,**body):
                res=client.post('/api/images/'+path,json=body,headers=headers);self.assertEqual(res.status_code,200,res.text);return res.json()
            def get(path):
                res=client.get('/api/images'+path,headers=headers);self.assertEqual(res.status_code,200,res.text);return res.json()
            def ids(data):return {x['id'] for x in data['items']}
            self.assertEqual(ids(get('?folder_ids=1,2')), {1,2,3,4})
            self.assertEqual(ids(get('?folder_ids=')), set())
            self.assertEqual(ids(get('')), set(range(1,7)))
            self.assertEqual(ids(post('color-search',color='#ff0000',folder_ids=[1,2])),{1,2,3,4})
            self.assertEqual(ids(post('color-search',color='#ff0000',folder_ids=[])),set())
            fake_embed=SimpleNamespace(fingerprint='test-fp',encode_queries=lambda q:np.array([[1,0]],dtype=np.float32),encode_images=lambda q:np.array([[1,0]],dtype=np.float32))
            fake_backend=SimpleNamespace(settings={'default_model':'test'},models=SimpleNamespace(embedder=lambda k:fake_embed,lock=RLock()))
            with patch.object(server,'B',fake_backend):
                self.assertEqual(ids(post('ai/search',query='red',model_key='test',folder_ids=[1,2])),{1,2,3,4})
                self.assertEqual(ids(post('ai/search',query='red',model_key='test',folder_ids=[])),set())
                self.assertEqual(ids(post('ai/search-by-image',image_path=str(thumb),model_key='test',folder_ids=[1,2])),{1,2,3,4})
                self.assertEqual(ids(get('/ai/similar/1?folder_ids=1,2&model_key=test')),{2,3,4})
            def groups(**kw):return [set(x['id'] for x in g) for g in post('duplicates',**kw)['groups']]
            self.assertEqual(groups(folder_ids=[1,2]),[{1,2,3}])
            self.assertEqual(groups(folder_ids=[1,2],ids=[2,3,6]),[{2,3}])
            self.assertEqual(groups(folder_ids=[]),[])
            self.assertEqual(post('duplicate-exclusions',groups=[{'ids':[1,2,3,6],'anchors':[2]},{'ids':[4,5],'anchors':[4,5]}])['excluded'],4)
            pairs={(x['image_a'],x['image_b']) for x in get('/duplicate-exclusions')['items']}
            self.assertEqual(pairs,{(1,2),(2,3),(2,6),(4,5)})
            self.assertEqual(groups(folder_ids=[1,2]),[{1,3}])
            post('duplicate-exclusions',ids=[1,2],restore=True)
            self.assertEqual(groups(folder_ids=[1]),[{1,2}])
            bad=client.post('/api/images/duplicate-exclusions',json={'groups':[{'ids':[1,99],'anchors':[1]}]},headers=headers)
            self.assertEqual(bad.status_code,409)
            self.assertEqual(len(get('/duplicate-exclusions')['items']),3)
