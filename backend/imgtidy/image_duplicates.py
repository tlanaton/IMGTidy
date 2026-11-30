"""Conservative duplicate candidate groups. No operation modifies originals."""
from collections import defaultdict
from pathlib import Path
import os
import struct


# Large scopes use deterministic random-hyperplane buckets, then verify actual
# cosine similarity. Small scopes retain exhaustive representative matching.
AI_EXACT_SCOPE = 5000
AI_BUCKET_LIMIT = 256
AI_TABLES = 8
AI_BITS = 16


def thumbnail_quality(path):
    """Weak proxy for detail and blockiness, not a source-quality measurement."""
    import numpy as np
    from PIL import Image
    try:
        with Image.open(path) as im:
            im = im.convert('L'); im.thumbnail((256, 256))
            a = np.asarray(im, dtype=np.float32)
        if min(a.shape) < 16: return None
        dx = np.abs(np.diff(a, axis=1)); dy = np.abs(np.diff(a, axis=0))
        detail = float((dx.mean() + dy.mean()) / 2)
        # Excess discontinuities at 8-pixel boundaries are a weak blocking cue.
        block = max(0., float((dx[:,7::8].mean()+dy[7::8,:].mean())/2)-detail)
        return detail - 2*block
    except (OSError, ValueError, TypeError):
        return None


def find_groups(conn, mode='exact', folder_id=None, ids=None, distance=4, folder_ids=None, model_key=None, threshold=0.98):
    if mode not in ('exact', 'visual', 'ai') or not 0 <= distance <= 4:
        raise ValueError('Invalid duplicate search mode or distance.')
    scope = set(map(int, ids)) if ids is not None else None
    sql = '''SELECT i.id,i.folder_id,i.filename,i.ext,i.size,i.width,i.height,i.format,i.used,
        i.sha256,i.ahash,i.thumbnail,f.name AS folder_name,f.path AS folder_path
        FROM images i JOIN image_folders f ON f.id=i.folder_id WHERE i.present=1 AND i.sha256 IS NOT NULL'''
    args = []
    if folder_ids is not None:
        fids = sorted(set(map(int, folder_ids)))
        if not fids: return {'groups': [], 'scanned': 0, 'candidate_cap_reached': False}
        sql += ' AND i.folder_id IN (' + ','.join('?' for _ in fids) + ')'; args.extend(fids)
    elif folder_id is not None:
        sql += ' AND i.folder_id=?'; args.append(int(folder_id))
    # For broad exact searches, let SQLite discard singleton hashes before
    # allocating Python metadata, groups or path sets. Scoped search-result
    # IDs are already bounded by the search result limit.
    scanned = None
    if mode == 'exact' and scope is None:
        scanned = conn.execute('SELECT COUNT(*) FROM (' + sql + ')', args).fetchone()[0]
        hash_sql = 'SELECT sha256 FROM (' + sql + ') GROUP BY sha256 HAVING COUNT(*) > 1'
        sql += ' AND i.sha256 IN (' + hash_sql + ')'
        args = args + args
    rows = [dict(r) for r in conn.execute(sql, args) if scope is None or r['id'] in scope]
    # Resolution first, then prefer lossless formats, then file size.
    lossless = {'PNG','BMP'}
    rows.sort(key=lambda r: (-(r['width'] or 0)*(r['height'] or 0), -int((r['format'] or '').upper() in lossless), -(r['size'] or 0), r['id']))
    if scanned is None: scanned = len(rows)
    seen_paths = set()
    unique_rows = []
    for row in rows:
        path = os.path.normcase(os.path.abspath(os.path.join(row['folder_path'], row['filename'])))
        if path not in seen_paths:
            unique_rows.append(row)
            seen_paths.add(path)
    rows = unique_rows
    del seen_paths, unique_rows
    vectors = {}
    signatures = {}
    approximate = mode == 'ai' and len(rows) > AI_EXACT_SCOPE
    if mode == 'ai':
        import numpy as np
        if not model_key or not 0.90 <= threshold <= 0.999:
            raise ValueError('Choose one AI model and a similarity threshold between 0.90 and 0.999.')
        wanted = {r['id'] for r in rows}
        projections = {}
        pending = defaultdict(list)
        def flush(key):
            batch = pending[key]
            if not batch: return
            if key not in projections:
                projections[key] = np.random.default_rng(42).standard_normal((key[1], AI_TABLES*AI_BITS), dtype=np.float32)
            matrix = np.stack([v for _,v in batch])
            bits = (matrix @ projections[key] >= 0).reshape(-1,AI_TABLES,AI_BITS)
            codes = (bits * (1 << np.arange(AI_BITS))).sum(axis=2)
            for (i,_),code in zip(batch,codes):
                signatures[i] = (key, struct.pack("<" + "H"*AI_TABLES, *map(int, code)))
            batch.clear()
        for e in conn.execute('SELECT image_id,fingerprint,vector FROM image_embeddings WHERE model_key=?',(model_key,)):
            i=e['image_id']
            if i not in wanted: continue
            v=np.frombuffer(e['vector'],dtype=np.float16).astype(np.float32); n=np.linalg.norm(v)
            if not n or not np.isfinite(n): continue
            v=v/n; key=(e['fingerprint'],v.size)
            # Half precision storage bounds vector memory; cosine is verified in float32.
            vectors[i]=(e['fingerprint'],v.astype(np.float16) if approximate else v)
            if approximate:
                pending[key].append((i,v))
                if len(pending[key])>=256: flush(key)
        if approximate:
            for key in pending: flush(key)
    excluded = defaultdict(set)
    for a,b in conn.execute('SELECT image_a,image_b FROM duplicate_exclusions'):
        excluded[a].add(b); excluded[b].add(a)
    def signature_keys(image_id):
        signature = signatures.get(image_id)
        if signature is None: return
        key, packed = signature
        for table, code in enumerate(struct.unpack("<" + "H"*AI_TABLES, packed)):
            yield (key, table, code)
    groups, hashes = [], []
    exact, bands = defaultdict(list), defaultdict(list)
    capped = False
    ai_bands = defaultdict(list)
    def bandkeys(h):
        # Five disjoint bands: <=4 bit differences guarantee at least one common band.
        return [(i, (h >> start) & ((1 << width)-1)) for i,(start,width) in enumerate(((0,13),(13,13),(26,13),(39,13),(52,12)))]
    for r in rows:
        try: h = int(r['ahash'],16) if r['ahash'] and len(r['ahash']) == 16 else None
        except ValueError: h = None
        candidates = list(exact[r['sha256']])
        if mode == 'visual' and h is not None:
            for key in bandkeys(h):
                bucket = bands[key]
                if len(bucket)>2000: capped = True
                candidates.extend(bucket[:2000])
        if mode == 'ai' and r['id'] in vectors:
            fp,v=vectors[r['id']]
            if approximate:
                pool = set()
                for key in signature_keys(r['id']):
                    bucket = ai_bands[key]
                    if len(bucket)>AI_BUCKET_LIMIT: capped = True
                    pool.update(bucket[:AI_BUCKET_LIMIT])
                pool = sorted(pool)
            else:
                pool = range(len(groups))
            vf = v.astype(np.float32)
            # Batch candidate verification while keeping representative order.
            # Bound temporary matrices even for exhaustive small-library matching.
            batch_ids, batch_vectors = [], []
            vn = float(np.linalg.norm(vf))
            def verify_batch():
                if not batch_ids: return
                matrix = np.stack(batch_vectors).astype(np.float32, copy=False)
                norms = np.linalg.norm(matrix, axis=1) * vn
                scores = np.divide(np.einsum('ij,j->i', matrix, vf), norms,
                                   out=np.zeros_like(norms), where=norms > 0)
                for g, score in zip(batch_ids, scores):
                    # Preserve the original scalar calculation near the threshold.
                    if abs(float(score)-threshold) < 1e-5:
                        other = vectors[groups[g][0]['id']][1].astype(np.float32)
                        score = float(vf @ other) / float(np.linalg.norm(vf)*np.linalg.norm(other))
                    if score >= threshold: candidates.append(g)
                batch_ids.clear(); batch_vectors.clear()
            for g in pool:
                rep = vectors.get(groups[g][0]['id'])
                if rep is None or rep[0]!=fp or rep[1].shape!=v.shape: continue
                batch_ids.append(g); batch_vectors.append(rep[1])
                if len(batch_ids) >= 128: verify_batch()
            verify_batch()
        chosen = None
        for g in dict.fromkeys(candidates):
            if excluded.get(r['id']) and any(member['id'] in excluded[r['id']] for member in groups[g]): continue
            if (mode == 'ai' and g not in exact[r['sha256']]) or r['sha256'] == groups[g][0]['sha256'] or (mode == 'visual' and h is not None and hashes[g] is not None and (h ^ hashes[g]).bit_count() <= distance):
                chosen = g; break
        if chosen is None:
            chosen = len(groups); groups.append([]); hashes.append(h)
            exact[r['sha256']].append(chosen)
            if approximate:
                for key in signature_keys(r['id']):
                    bucket = ai_bands[key]
                    if len(bucket) < AI_BUCKET_LIMIT: bucket.append(chosen)
                    else: capped = True
            if mode == 'visual' and h is not None:
                for key in bandkeys(h):
                    bucket = bands[key]
                    if len(bucket) < 2000: bucket.append(chosen)
                    else: capped = True
        groups[chosen].append(r)
    ai_indexed = len(vectors) if mode == "ai" else None
    vectors.clear(); signatures.clear(); ai_bands.clear(); bands.clear(); exact.clear(); hashes.clear()
    output = []
    for group in groups:
        if len(group)<2: continue
        kind = 'Exact' if len({r['sha256'] for r in group})==1 else ('AI candidate' if mode=='ai' else 'Visual candidate')
        # Only break ties at equal resolution and format preference. Do not let
        # thumbnail sharpness override resolution or lossless preference.
        if kind != 'Exact':
            best=group[0]
            rank=lambda r: ((r['width'] or 0)*(r['height'] or 0), (r['format'] or '').upper() in lossless)
            tied=[r for r in group if rank(r)==rank(best)]
            if len(tied)>1:
                scores=[thumbnail_quality(r['thumbnail']) if r['thumbnail'] else None for r in tied]
                if all(q is not None for q in scores):
                    winner=tied[max(range(len(tied)),key=lambda j:scores[j])]
                    group.remove(winner); group.insert(0,winner)
        for i,r in enumerate(group):
            r['path'] = str(Path(r.pop('folder_path')) / r['filename'])
            r.pop('sha256'); r.pop('ahash'); r.pop('thumbnail')
            r['thumbnail_url'] = f"/api/images/{r['id']}/thumbnail"
            r['duplicate_group'] = group[0]['id']; r['duplicate_kind'] = kind
            r['recommended'] = i==0
        output.append(group)
    return {'groups': output, 'scanned':scanned, 'candidate_cap_reached':capped, 'approximate':approximate, 'ai_indexed':ai_indexed}
