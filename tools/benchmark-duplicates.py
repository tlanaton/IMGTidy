"""Synthetic benchmark; run with PYTHONPATH=backend and OPENBLAS_NUM_THREADS=1."""
import argparse
import tempfile
import time
from pathlib import Path
import numpy as np
import psutil
from imgtidy import image_library, image_duplicates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--count', type=int, default=100000)
    parser.add_argument('--dim', type=int, default=512)
    parser.add_argument('--mode', choices=('visual', 'ai', 'both'), default='both',
                        help='Run either algorithm separately to isolate time and memory.')
    args = parser.parse_args()
    n, dim = args.count, args.dim
    if n < 1000 or dim < 16: parser.error('Require at least 1000 images and 16 dimensions')
    pairs = 100
    rng = np.random.default_rng(26)
    with tempfile.TemporaryDirectory() as tmp:
        conn = image_library.connect_image_db(Path(tmp)/'images.db')
        conn.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(1,?,?,0)', (tmp,'synthetic'))
        planted = {}
        for start in range(0,n,1000):
            count = min(1000,n-start)
            vectors = rng.standard_normal((count,dim),dtype=np.float32)
            vectors /= np.linalg.norm(vectors,axis=1,keepdims=True)
            hashes = rng.integers(0,2**64,size=count,dtype=np.uint64)
            rows=[]; embeddings=[]
            for j in range(count):
                i=start+j+1
                v=vectors[j]; h=int(hashes[j])
                if i <= pairs: planted[i]=(v.copy(),h)
                elif i > n-pairs:
                    ref=i-(n-pairs)
                    old,h=planted[ref]
                    v=old+0.004*rng.standard_normal(dim,dtype=np.float32)
                    v/=np.linalg.norm(v); h ^= 3
                rows.append((i,f'{i}.png',f'{i:064x}',f'{h:016x}'))
                embeddings.append((i,dim,v.astype(np.float16).tobytes()))
            conn.executemany("INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,sha256,ahash,format) VALUES(?,1,?,'.png',100,0,100,100,?,?,'PNG')",rows)
            conn.executemany("INSERT INTO image_embeddings(image_id,model_key,fingerprint,dim,vector,created_at) VALUES(?,'test','fp',?,?,0)",embeddings)
        conn.commit()
        failed = False
        print(f'Prepared {n:,} synthetic records ({dim} dimensions).', flush=True)
        for mode in ('visual','ai') if args.mode == 'both' else (args.mode,):
            print(f'Starting {mode} matching...', flush=True)
            start=time.perf_counter(); result=image_duplicates.find_groups(conn,mode,model_key='test',threshold=.98); elapsed=time.perf_counter()-start
            groups=[{r['id'] for r in g} for g in result['groups']]
            detected=sum(any({i,n-pairs+i}<=g for g in groups) for i in range(1,pairs+1))
            print(f'{mode}: {elapsed:.3f}s, planted pairs {detected}/{pairs}, groups={len(groups)}, capped={result["candidate_cap_reached"]}, RSS={psutil.Process().memory_info().rss/2**20:.1f} MiB',flush=True)
            failed |= detected != pairs
        conn.close()
        if failed:
            raise SystemExit("One or more planted duplicate pairs were missed.")

if __name__=='__main__': main()
