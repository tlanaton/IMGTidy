import tempfile
import unittest
from pathlib import Path
from imgtidy.image_library import connect_image_db, set_not_duplicate
from imgtidy.image_duplicates import find_groups

class ExactPrefilterTests(unittest.TestCase):
    def test_scoped_hash_prefilter_matches_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            with connect_image_db(Path(tmp)/'images.db') as c:
                for f in (1,2):
                    c.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(?,?,?,0)',(f,str(Path(tmp)/str(f)),str(f)))
                for i in range(1,1001):
                    f=1 if i<501 else 2
                    sha='duplicate' if i in (1,2,501,502) else str(i)
                    c.execute('INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,sha256) VALUES(?,?,?,\'.jpg\',100,0,100,100,?)',(i,f,f'{i}.jpg',sha))
                c.commit()
                set_not_duplicate(c,1,2)
                for scope in (None,[1],[2],[1,2],[]):
                    actual=find_groups(c,folder_ids=scope)
                    reference=find_groups(c,folder_ids=scope,ids=list(range(1,1001)))
                    self.assertEqual(actual,reference)
                self.assertEqual(find_groups(c)['scanned'],1000)
            c.close()
