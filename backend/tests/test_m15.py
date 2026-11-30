import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image, ImageFilter
from imgtidy import image_library, image_duplicates

class LargeDuplicateTests(unittest.TestCase):
    def test_large_scope_and_exclusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            c=image_library.connect_image_db(Path(tmp)/'images.db')
            c.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(1,?,?,0)',(tmp,'test'))
            rng=np.random.default_rng(18)
            v=rng.normal(size=(5101,64)).astype(np.float32)
            v/=np.linalg.norm(v,axis=1,keepdims=True)
            v[-1]=v[0]
            c.executemany('INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,sha256) VALUES(?,1,?,\'.jpg\',100,0,100,100,?)',((i+1,f'{i}.jpg',str(i)) for i in range(len(v))))
            c.executemany('INSERT INTO image_embeddings(image_id,model_key,fingerprint,dim,vector,created_at) VALUES(?,\'test\',\'fp\',64,?,0)',((i+1,x.astype(np.float16).tobytes()) for i,x in enumerate(v)))
            c.commit()
            result=image_duplicates.find_groups(c,'ai',model_key='test',threshold=.98)
            self.assertTrue(result['approximate']); self.assertEqual(result['ai_indexed'],5101)
            self.assertEqual([[r['id'] for r in g] for g in result['groups']],[[1,5101]])
            image_library.set_not_duplicate(c,1,5101)
            self.assertEqual(image_duplicates.find_groups(c,'ai',model_key='test',threshold=.98)['groups'],[])
            c.close()
    def test_detail_tiebreaker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); c=image_library.connect_image_db(root/'images.db')
            c.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(1,?,?,0)',(tmp,'test'))
            sharp=Image.fromarray(np.random.default_rng(10).integers(0,256,(128,128),dtype=np.uint8))
            sharp.filter(ImageFilter.GaussianBlur(4)).save(root/'soft.png'); sharp.save(root/'sharp.png')
            for i,name,size in [(1,'soft.png',1000),(2,'sharp.png',500)]:
                c.execute('INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,sha256,ahash,format,thumbnail) VALUES(?,1,?,\'.png\',?,0,128,128,?,\'0000000000000000\',\'PNG\',?)',(i,name,size,str(i),str(root/name)))
            c.commit(); g=image_duplicates.find_groups(c,'visual')['groups'][0]
            self.assertEqual(g[0]['id'],2); self.assertTrue(g[0]['recommended']); c.close()
