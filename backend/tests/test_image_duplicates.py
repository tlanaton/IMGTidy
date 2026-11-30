import tempfile
import unittest
from pathlib import Path
from imgtidy.image_library import connect_image_db, set_not_duplicate, remove_duplicate_exclusion
from imgtidy.image_duplicates import find_groups

class DuplicateTests(unittest.TestCase):
    def test_exact_visual_scope_and_exclusions(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = connect_image_db(Path(tmp)/'images.db')
            for f in (1,2): c.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(?,?,?,0)',(f,str(Path(tmp)/str(f)),str(f)))
            for i,f,sha,ah,w in [(1,1,'a','0000000000000000',100),(2,1,'a','0000000000000000',200),(3,2,'b','0000000000000001',300),(4,2,'c','ffffffffffffffff',400)]:
                c.execute('INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,sha256,ahash) VALUES(?,?,?,?,100,0,?,?,?,?)',(i,f,str(i)+'.png','.png',w,w,sha,ah))
            c.commit()
            self.assertEqual([[r['id'] for r in g] for g in find_groups(c)['groups']],[[2,1]])
            self.assertTrue(find_groups(c)['groups'][0][0]['recommended'])
            self.assertEqual([[r['id'] for r in g] for g in find_groups(c,'visual')['groups']],[[3,2,1]])
            self.assertEqual(find_groups(c,folder_id=2)['groups'],[])
            self.assertEqual(find_groups(c,ids=[])['groups'],[])
            self.assertEqual(find_groups(c,ids=[1,3])['groups'],[])
            set_not_duplicate(c,1,3)
            c.close(); c=connect_image_db(Path(tmp)/'images.db')
            self.assertFalse(any({1,3} <= {r['id'] for r in g} for g in find_groups(c,'visual')['groups']))
            remove_duplicate_exclusion(c,1,3)
            self.assertTrue(any({1,3} <= {r['id'] for r in g} for g in find_groups(c,'visual')['groups']))
            c.close()
