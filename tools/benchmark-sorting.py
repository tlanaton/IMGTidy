"""Synthetic CPU scoring benchmark; excludes SQLite, inference and GUI."""
import argparse, time, sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from imgtidy.sorting import semantic_scores
p=argparse.ArgumentParser();p.add_argument('--count',type=int,default=150000);a=p.parse_args()
rng=np.random.default_rng(42)
for dim in (768,1152):
    def normalized(n):
        x=rng.standard_normal((n,dim),dtype=np.float32);return x/np.linalg.norm(x,axis=1,keepdims=True)
    q=normalized(1)[0];centres=[normalized(8),normalized(8)]
    timings=[0.,0.];total=0.
    for i in range(0,a.count,256):
        x=normalized(min(256,a.count-i)).astype(np.float16)
        t=time.perf_counter();x=x.astype(np.float32);x/=np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-8);y=semantic_scores(x,q);timings[0]+=time.perf_counter()-t
        t=time.perf_counter();z=semantic_scores(x,q,centres,.5);timings[1]+=time.perf_counter()-t;total+=float(z.sum())
    print(f'{a.count:,} records, {dim} dimensions: normalization + linear {timings[0]:.3f}s; additional blended prototype scoring {timings[1]:.3f}s; checksum {total:.6f}')
