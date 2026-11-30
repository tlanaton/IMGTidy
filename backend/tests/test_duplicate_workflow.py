import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from imgtidy import server, image_library

class DuplicateWorkflowTests(unittest.TestCase):
    def test_anchored_exclusion_and_intersected_scope(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server,'image_library_root',return_value=Path(tmp)):
            c=image_library.connect_image_db(Path(tmp)/'images.db')
            for f in (1,2):
                c.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(?,?,?,0)',(f,str(Path(tmp)/str(f)),str(f)))
            for i,f in ((1,1),(2,1),(3,1),(4,2)):
                c.execute('INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,sha256,ahash) VALUES(?,?,?,?,100,0,100,100,?,?)',(i,f,f'{i}.png','.png','a','0000000000000000'))
            c.commit();c.close()
            client=TestClient(server.app); h={'x-imgtidy-token':server.TOKEN}
            def groups(**kw):
                r=client.post('/api/images/duplicates',json=kw,headers=h);self.assertEqual(r.status_code,200,r.text);return [[x['id'] for x in g] for g in r.json()['groups']]
            self.assertEqual(groups(folder_id=1,ids=[1,2,4]),[[1,2]])
            self.assertEqual(groups(folder_id=1,ids=[]),[])
            r=client.post('/api/images/duplicate-exclusions',json={'anchor_id':2,'peer_ids':[1,3]},headers=h)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(groups(folder_id=1),[[1,3]])
            r=client.get('/api/images/duplicate-exclusions',headers=h)
            self.assertEqual({(x['image_a'],x['image_b']) for x in r.json()['items']},{(1,2),(2,3)})
            r=client.post('/api/images/duplicate-exclusions',json={'anchor_id':1,'peer_ids':[3,999]},headers=h)
            self.assertEqual(r.status_code,409)
            self.assertEqual(groups(folder_id=1),[[1,3]])
            for pair in ([1,2],[2,3]):
                self.assertEqual(client.post('/api/images/duplicate-exclusions',json={'ids':pair,'restore':True},headers=h).status_code,200)
            self.assertEqual(groups(folder_id=1),[[1,2,3]])
