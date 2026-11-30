import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from threading import RLock
from unittest.mock import patch
import numpy as np
from fastapi.testclient import TestClient
from imgtidy import server, image_library
from imgtidy.image_duplicates import find_groups

class ReferenceAndDuplicateTests(unittest.TestCase):
    def test_references_and_ai_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server,'image_library_root',return_value=Path(tmp)):
            c=image_library.connect_image_db(Path(tmp)/'images.db')
            for f in (1,2): c.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(?,?,?,0)',(f,str(Path(tmp)/str(f)),str(f)))
            for i,f,v,fmt in [(1,1,[1,0],'JPEG'),(2,1,[0,1],'JPEG'),(3,1,[.707,.707],'JPEG'),(4,1,[.999,.02],'PNG'),(5,2,[.707,.707],'JPEG')]:
                c.execute('INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,sha256,format) VALUES(?,?,?,?,100,0,100,100,?,?)',(i,f,str(i)+'.jpg','.jpg',str(i),fmt))
                c.execute('INSERT INTO image_embeddings(image_id,model_key,fingerprint,dim,vector,created_at) VALUES(?,?,?,?,?,0)',(i,'test','fp',2,np.array(v,dtype=np.float16).tobytes()))
            c.commit()
            groups=find_groups(c,'ai',folder_ids=[1],model_key='test',threshold=.98)['groups']
            self.assertEqual([[r['id'] for r in g] for g in groups],[[4,1]])
            image_library.set_not_duplicate(c,1,4)
            self.assertEqual(find_groups(c,'ai',folder_ids=[1],model_key='test',threshold=.98)['groups'],[])
            c.close()
            fake=SimpleNamespace(fingerprint='fp')
            with patch.object(server,'B',SimpleNamespace(settings={'default_model':'test'},models=SimpleNamespace(embedder=lambda k:fake,lock=RLock()))):
                client=TestClient(server.app); h={'x-imgtidy-token':server.TOKEN}
                r=client.post('/api/images/ai/search-by-references',json={'ids':[1,2],'model_key':'test','folder_ids':[1]},headers=h)
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual([x['id'] for x in r.json()['items']],[3,4])
                r=client.post('/api/images/ai/search-by-references',json={'ids':[1,99],'model_key':'test'},headers=h)
                self.assertEqual(r.status_code,400)
