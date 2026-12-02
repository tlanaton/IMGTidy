import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from contextlib import nullcontext
import numpy as np
from PIL import Image
from imgtidy import image_library, sorting, server


class SortingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'library';self.source=Path(self.tmp.name)/'photos';self.source.mkdir()
        for name,color in [('a','red'),('b','blue'),('c','green'),('d','yellow')]:Image.new('RGB',(16,16),color).save(self.source/(name+'.png'))
        self.conn=image_library.connect_image_db(self.root/'images.db');self.addCleanup(self.conn.close)
        self.folder=image_library.add_image_folder(self.conn,self.source);image_library.scan_image_folder(self.conn,self.folder)
        self.rows={}
        for row in self.conn.execute('SELECT id,filename FROM images').fetchall():
            image_library.index_image(self.conn,row['id'],self.root/'thumbnails')
            self.rows[row['filename'][0]]=dict(self.conn.execute('SELECT id,sha256 FROM images WHERE id=?',(row['id'],)).fetchone())
        for name,vec in [('a',[-1,0]),('b',[1,0]),('c',[0,1]),('d',[0,-1])]:
            self.conn.execute('INSERT INTO image_embeddings VALUES(?,?,?,?,?,?)',(self.rows[name]['id'],'openclip','fp',2,np.array(vec,np.float16).tobytes(),0))
        self.conn.commit()
    def rank(self,learning=True):return [i for i,_ in sorting.rank(self.conn,[('openclip','fp',np.array([1.,0.],np.float32))],learning=learning)]
    def test_initial_ranking_and_scope(self):
        ids=self.rank();self.assertEqual(ids[0],self.rows['a']['id']);self.assertEqual(ids[-1],self.rows['b']['id'])
        self.assertEqual(sorting.rank(self.conn,[('openclip','wrong',np.array([1.,0.]))]),[])
        self.assertEqual(sorting.rank(self.conn,[('openclip','fp',np.array([1.,0.]))],' AND i.folder_id=?',[999]),[])
        self.conn.execute('UPDATE image_folders SET removed=1 WHERE id=?',(self.folder,));self.assertEqual(self.rank(),[])
        self.assertEqual(len(sorting.prompt_pairs({'clothing':'ignore','face':'ignore'})),2)
        self.assertEqual(len(sorting.prompt_pairs({'clothing':'swimwear','face':'bonus'})),4)
    def test_feedback_persistence_and_learning(self):
        a,b=self.rows['a'],self.rows['b']
        self.assertEqual(sorting.decide(self.conn,[a],'keep'),{a['sha256']:'pending'})
        self.assertEqual(sorting.learned_direction(self.conn,'openclip','fp',2)[1],0)
        sorting.decide(self.conn,[b],'reject')
        direction,strength,counts=sorting.learned_direction(self.conn,'openclip','fp',2)
        self.assertLess(direction[0],-.99);self.assertGreater(strength,0);self.assertEqual(counts,{'keep':1,'reject':1})
        self.assertNotIn(a['id'],self.rank());self.assertNotIn(b['id'],self.rank())
        sorting.decide(self.conn,[b],'reject');self.assertEqual(sorting.stats(self.conn),{'keep':1,'reject':1})
        # Deleting the library row cannot cascade to training data.
        self.conn.execute('DELETE FROM images WHERE id=?',(b['id'],));self.conn.commit()
        self.assertEqual(sorting.learned_direction(self.conn,'openclip','fp',2)[2],{'keep':1,'reject':1})
        reopened=image_library.connect_image_db(self.root/'images.db');self.addCleanup(reopened.close)
        self.assertEqual(sorting.stats(reopened),{'keep':1,'reject':1})
        sorting.decide(self.conn,[a],'pending');self.assertIn(a['id'],self.rank());self.assertEqual(sorting.stats(self.conn),{'reject':1})
        self.assertEqual(sorting.learned_direction(self.conn,'openclip','fp',2)[1],0)
    def test_bulk_validation_and_hash_dedup(self):
        a,b=self.rows['a'],self.rows['b'];bad=dict(b,sha256='0'*64)
        with self.assertRaises(ValueError):sorting.decide(self.conn,[a,bad],'reject')
        self.assertEqual(sorting.stats(self.conn),{})
        self.assertEqual(sorting.decide(self.conn,[a,a],'reject'),{a['sha256']:'pending'})
        self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM sorting_examples').fetchone()[0],1)
        self.assertTrue((self.source/'a.png').is_file())
        self.assertEqual(sorting.decide(self.conn,[a],'keep'),{a['sha256']:'reject'})
        self.assertEqual(sorting.stats(self.conn),{'keep':1})
    def test_feedback_changes_ranking(self):
        # Many synthetic examples provide enough support to overcome the initial prior.
        for i in range(80):
            for label,vec,offset in [('keep',[0,-1],0),('reject',[0,1],1000)]:
                sha=f'{i+offset+10000:064x}';self.conn.execute('INSERT INTO sorting_decisions VALUES(?,?,0)',(sha,label));self.conn.execute('INSERT INTO sorting_examples VALUES(?,?,?,?,?)',(sha,'openclip','fp',2,np.asarray(vec,np.float16).tobytes()))
        self.conn.commit();learned=self.rank();initial=self.rank(False)
        self.assertEqual(learned[0],self.rows['c']['id']);self.assertEqual(learned[-1],self.rows['d']['id'])
        self.assertNotEqual(learned,initial)
    def test_adaptive_groups_no_quota_and_insufficient_feedback(self):
        query=np.array([1.,0.],np.float32)
        queries=[('openclip','fp',query)]
        groups={};before=sorting.rank(self.conn,queries,grouping=groups)
        self.assertEqual(set(groups.values()),{'Mid'})
        for i in range(20):
            for label,vec,offset in [('keep',[.8,.6],0),('reject',[-.8,.6],100)]:
                sha=f'{i+offset+10000:064x}'
                self.conn.execute('INSERT INTO sorting_decisions VALUES(?,?,0)',(sha,label))
                self.conn.execute('INSERT INTO sorting_examples VALUES(?,?,?,?,?)',(sha,'openclip','fp',2,np.asarray(vec,np.float16).tobytes()))
        self.conn.commit()
        groups={};ranked=sorting.rank(self.conn,queries,grouping=groups)
        self.assertEqual(ranked,sorting.rank(self.conn,queries))
        self.assertEqual(groups[self.rows['a']['id']],'Low')
        self.assertEqual(groups[self.rows['b']['id']],'High')
        self.assertEqual(groups[self.rows['c']['id']],'Mid')
        self.conn.execute('UPDATE image_embeddings SET vector=?',(np.array([1,0],np.float16).tobytes(),));self.conn.commit()
        groups={};sorting.rank(self.conn,queries,grouping=groups)
        self.assertEqual(set(groups.values()),{'High'})
        groups={};sorting.rank(self.conn,queries,learning=False,grouping=groups)
        self.assertEqual(set(groups.values()),{'Mid'})
        self.conn.execute('UPDATE sorting_examples SET vector=?',(np.array([1,0],np.float16).tobytes(),));self.conn.commit()
        groups={};sorting.rank(self.conn,queries,grouping=groups)
        self.assertEqual(set(groups.values()),{'Mid'})

    def test_multimodal_preferences(self):
        # Opposite keep styles cancel in a single mean, but remain distinct clusters.
        for i in range(80):
            for label,vec,offset in [('keep',[1,0] if i%2 else [-1,0],0),('reject',[0,1] if i%2 else [0,-1],1000)]:
                sha=f'{i+offset+20000:064x}'
                self.conn.execute('INSERT INTO sorting_decisions VALUES(?,?,0)',(sha,label))
                self.conn.execute('INSERT INTO sorting_examples VALUES(?,?,?,?,?)',(sha,'openclip','fp',2,np.asarray(vec,np.float16).tobytes()))
        self.conn.commit()
        _,_,counts=sorting.learned_direction(self.conn,'openclip','fp',2)
        centres=sorting.feedback_prototypes(self.conn,'openclip','fp',2,counts)
        self.assertEqual([len(c) for c in centres],[2,2])
        scores=sorting.semantic_scores(np.array([[1,0],[-1,0],[0,1],[0,-1]],np.float32),np.zeros(2,np.float32),centres,.5)
        self.assertGreater(min(scores[:2]),max(scores[2:]))
        groups={}; ranked=sorting.rank(self.conn,[('openclip','fp',np.zeros(2))],grouping=groups)
        self.assertEqual({i for i,_ in ranked[-2:]},{self.rows['a']['id'],self.rows['b']['id']})
        self.assertEqual({i for i,_ in ranked[:2]},{self.rows['c']['id'],self.rows['d']['id']})
        self.assertEqual(ranked,sorting.rank(self.conn,[('openclip','fp',np.zeros(2))]))

    def test_backup_restore_and_invalid_rollback(self):
        sorting.decide(self.conn,[self.rows['a']],'keep');sorting.decide(self.conn,[self.rows['b']],'reject')
        backup=sorting.export_learning(self.conn,Path(self.tmp.name));self.assertTrue(backup.is_file())
        with sqlite3.connect(backup) as c:
            self.assertEqual({r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")},{'sorting_decisions','sorting_examples'})
        sorting.decide(self.conn,[self.rows['a']],'pending')
        self.assertEqual(sorting.import_learning(self.conn,backup),{'keep':1,'reject':1})
        with sqlite3.connect(backup) as c:c.execute("UPDATE sorting_examples SET vector=X'0000'")
        with self.assertRaises(ValueError):sorting.import_learning(self.conn,backup)
        self.assertEqual(sorting.stats(self.conn),{'keep':1,'reject':1});self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM sorting_examples').fetchone()[0],2)
    def test_api_rank_and_recycle_guard(self):
        model=Mock(fingerprint='fp');model.encode_queries.side_effect=lambda texts:np.array([[1.,0.] if i%2==0 else [-1.,0.] for i in range(len(texts))],np.float32)
        manager=Mock(lock=nullcontext());manager.embedder.return_value=model
        settings={'default_model':'openclip','models':{'openclip':{'enabled':True}}}
        a,b=self.rows['a'],self.rows['b']
        with patch.object(server,'image_library_root',return_value=self.root),patch.object(server,'image_job',None),patch.object(server,'image_ai_job',None),patch.object(server,'B',Mock(models=manager,settings=settings)),patch('send2trash.send2trash',side_effect=lambda p:Path(p).unlink()) as trash:
            result=server.images_sorting_rank({'profile':{'clothing':'ignore','face':'ignore'},'model_keys':['openclip'],'folder_ids':[self.folder]})
            self.assertEqual([it['id'] for it in result['items']],self.rank());self.assertEqual(result['unranked'],0)
            # Kept or unreviewed images cannot be deleted from the Sorting workflow.
            server.images_sorting_decide({'entries':[a],'decision':'keep'})
            server.images_sorting_decide({'entries':[b],'decision':'reject'})
            self.assertEqual([it['id'] for it in server.images_sorting_review({'decision':'reject'})['items']],[b['id']])
            payload={'ids':[a['id'],b['id']],'sorting_rejected':True,'expected_hashes':{str(a['id']):a['sha256'],str(b['id']):'0'*64}}
            self.assertEqual(server.images_delete(payload)['moved_to_recycle_bin'],[]);self.assertEqual(trash.call_count,0)
            payload['expected_hashes'][str(b['id'])]=b['sha256']
            self.assertEqual(server.images_delete(payload)['moved_to_recycle_bin'],[b['id']]);self.assertEqual(trash.call_count,1)
            server.images_cleanup();self.assertTrue((self.source/'a.png').exists())
            self.assertEqual(sorting.stats(self.conn),{'keep':1,'reject':1})
            self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM sorting_examples').fetchone()[0],2)
            server.images_sorting_reset();self.assertEqual(sorting.stats(self.conn),{})
