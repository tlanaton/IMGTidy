"""Local suitability ranking. Feedback is content-addressed, independent of image rows.
Scores are relative ranking signals, not probabilities or verified detections.
"""
import numpy as np
import time
from pathlib import Path

FRAMING = {
    'any': ('a photograph with a clearly visible person', 'a photograph with no visible person or an indistinct person'),
    'prominent': ('a photograph with a clearly visible person as the main subject', 'a scene with no person or tiny distant people in the background'),
    'close': ('a close-up photograph of a prominent person filling most of the frame', 'a wide scene with a small distant person or no person'),
}
CLOTHING = {
    'minimal': 'an adult wearing minimal clothing', 'swimwear': 'an adult wearing swimwear or underwear',
    'light': 'a person wearing light summer clothing such as shorts or a sleeveless top',
    'casual': 'a person wearing everyday casual clothing', 'full': 'a person wearing a full everyday outfit',
    'heavy': 'a person wearing heavy layers or covering winter clothing',
}

def unit(v):
    v = np.asarray(v, dtype=np.float32)
    n = np.linalg.norm(v)
    return v / n if np.isfinite(n) and n > 1e-8 else np.zeros_like(v)


def prompt_pairs(profile):
    framing = profile.get('framing', 'prominent')
    pairs = [(FRAMING.get(framing, FRAMING['prominent']), 3.0),
             (('a clear unobstructed sharp photograph of a person', 'a blurry obscured indistinct person or cluttered scene'), 1.0)]
    clothing = profile.get('clothing', 'ignore')
    if clothing in CLOTHING:
        opposite = 'a person wearing heavy or fully covering clothing' if clothing in ('minimal','swimwear','light') else 'a person wearing swimwear or light summer clothing'
        pairs.append(((CLOTHING[clothing], opposite), .7))
    face = profile.get('face', 'bonus')
    if face in ('bonus', 'prefer'):
        pairs.append((('a photograph of a person with a clearly visible face', 'a photograph with the face hidden or outside the frame'), .25 if face == 'bonus' else .65))
    return pairs


def learned_direction(conn, key, fingerprint, dim):
    sums = {'keep': np.zeros(dim, np.float32), 'reject': np.zeros(dim, np.float32)}
    counts = dict.fromkeys(sums, 0)
    for row in conn.execute('''SELECT d.decision,e.vector FROM sorting_examples e JOIN sorting_decisions d USING(sha256)
        WHERE e.model_key=? AND e.fingerprint=? AND e.dim=?''', (key, fingerprint, dim)):
        try: v = np.frombuffer(row['vector'], np.float16)
        except ValueError: continue
        if v.size != dim or not np.isfinite(v).all(): continue
        sums[row['decision']] += unit(v); counts[row['decision']] += 1
    if min(counts.values()) == 0: return np.zeros(dim, np.float32), 0.0, counts
    # Both classes required; saturates gradually, leaving an initial semantic prior.
    direction = unit(sums['keep']/counts['keep'] - sums['reject']/counts['reject'])
    strength = .8 * min(counts.values()) / (min(counts.values()) + 20) if np.any(direction) else 0.0
    return direction, strength, counts


def feedback_prototypes(conn, key, fingerprint, dim, counts):
    """Bounded online spherical clusters; all valid examples are streamed.

    Deterministic hash order, at most eight centres per class, no new stored data.
    Small isolated clusters cannot influence the ranking.
    """
    if min(counts.values(), default=0) < 20:
        return None
    clusters = {'keep': [], 'reject': []}
    for row in conn.execute("""SELECT d.decision,e.vector FROM sorting_examples e
        JOIN sorting_decisions d USING(sha256) WHERE e.model_key=? AND e.fingerprint=? AND e.dim=?
        ORDER BY e.sha256""", (key, fingerprint, dim)):
        try: v = np.frombuffer(row['vector'], np.float16)
        except ValueError: continue
        if v.size != dim or not np.isfinite(v).all() or not np.any(v): continue
        v = unit(v)
        group = clusters[row['decision']]
        similarities = [float(c[0] @ v) for c in group]
        best = int(np.argmax(similarities)) if similarities else -1
        if best < 0 or (similarities[best] < .65 and len(group) < 8):
            group.append([v, v.copy(), 1])
        else:
            c = group[best]; c[1] += v; c[2] += 1; c[0] = unit(c[1])
    centres = [np.asarray([c[0] for c in clusters[label] if c[2] >= 3], np.float32)
               for label in ('keep','reject')]
    if any(not len(c) for c in centres) or max(map(len, centres)) < 2:
        return None
    return centres


def semantic_scores(matrix, query, prototypes=None, mix=0.):
    linear = np.einsum('ij,j->i', matrix, query)
    if prototypes is None or not mix: return linear
    keep, reject = prototypes
    local = (np.max(matrix @ keep.T, axis=1) - np.max(matrix @ reject.T, axis=1)) / 2
    return (1-mix)*linear + mix*local


def resolution_adjustment(width, height, preferred):
    if str(preferred) not in ('480','720','1080','2160') or not width or not height or min(width,height)<=0:
        return 0.
    ratio=min(width,height)/int(preferred)
    # Penalty only; high resolution never boosts unsuitable content.
    return -.65 * max(0., 1.-ratio)**1.5


def feedback_thresholds(conn, key, fingerprint, query, prototypes=None, mix=0.):
    """Heuristic thresholds from matching labelled semantic vectors, not probabilities.

    Use a broad uncertainty band when the classes overlap. Require both classes
    and a meaningful median separation. Deleted originals remain valid examples.
    """
    values = {'keep': [], 'reject': []}
    for row in conn.execute("""SELECT d.decision,e.vector FROM sorting_examples e
        JOIN sorting_decisions d USING(sha256) WHERE e.model_key=? AND e.fingerprint=? AND e.dim=?""",
        (key, fingerprint, query.size)):
        try: v = np.frombuffer(row['vector'], np.float16)
        except ValueError: continue
        if v.size == query.size and np.isfinite(v).all() and np.any(v):
            values[row['decision']].append(float(semantic_scores(unit(v)[None,:], query, prototypes, mix)[0]))
    if min(map(len, values.values())) < 20:
        return None
    reject, keep = values['reject'], values['keep']
    if np.median(keep) - np.median(reject) < .05:
        return None
    r, k = float(np.quantile(reject,.8)), float(np.quantile(keep,.2))
    center = (r+k)/2
    return min(r,k,center-.025), max(r,k,center+.025)


def suitability_band(score, low, high):
    return 'Low' if score < low else 'High' if score > high else 'Mid'


def rank(conn, model_queries, scope='', args=(), learning=True, person_framing=None, resolution='ignore', grouping=None):
    scores = {}
    bounds = {}
    for key, fingerprint, prior in model_queries:
        prior = unit(prior)
        direction, strength, counts = learned_direction(conn, key, fingerprint, prior.size) if learning else (prior, 0, {})
        query = (1-strength)*prior + strength*direction
        prototypes = feedback_prototypes(conn,key,fingerprint,prior.size,counts) if learning else None
        mix = .65 * min(counts.values()) / (min(counts.values()) + 20) if prototypes is not None else 0.
        thresholds = feedback_thresholds(conn,key,fingerprint,query,prototypes,mix) if grouping is not None and learning else None
        rows = conn.execute('''SELECT i.id,e.vector FROM image_embeddings e JOIN images i ON i.id=e.image_id
            JOIN image_folders f ON f.id=i.folder_id LEFT JOIN sorting_decisions d ON d.sha256=i.sha256
            WHERE i.present=1 AND f.removed=0 AND i.sha256 IS NOT NULL AND i.thumbnail IS NOT NULL
            AND d.decision IS NULL AND e.model_key=? AND e.fingerprint=?''' + scope, [key, fingerprint, *args])
        while batch := rows.fetchmany(256):
            valid = []
            for row in batch:
                try: v = np.frombuffer(row['vector'], np.float16)
                except ValueError: continue
                if v.size == query.size and np.isfinite(v).all(): valid.append((row['id'], v))
            if not valid: continue
            matrix = np.asarray([v for _, v in valid], dtype=np.float32)
            matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-8)
            for (image_id, _), score in zip(valid, semantic_scores(matrix,query,prototypes,mix)):
                total, count = scores.get(image_id, (0., 0)); scores[image_id] = (total + float(score), count+1)
                if thresholds is not None:
                    lo,hi,n = bounds.get(image_id,(0.,0.,0))
                    bounds[image_id] = (lo+thresholds[0],hi+thresholds[1],n+1)
    adjustments = {}
    if person_framing is not None:
        from .person_detection import MODEL, adjustment
        for row in conn.execute("SELECT p.image_id,p.confidence,p.area FROM person_measurements p JOIN images i ON i.id=p.image_id WHERE p.sha256=i.sha256 AND p.model=?" + scope, [MODEL,*args]):
            adjustments[row[0]]=adjustment(row[1],row[2],person_framing)
    if str(resolution) in ('480','720','1080','2160'):
        for row in conn.execute("SELECT i.id,i.width,i.height FROM images i WHERE i.present=1"+scope,args):
            if row[0] in scores: adjustments[row[0]]=adjustments.get(row[0],0.)+resolution_adjustment(row[1],row[2],resolution)
    ranked = sorted(((i, s/n+adjustments.get(i,0.)) for i,(s,n) in scores.items()), key=lambda x:(x[1],x[0]))
    if grouping is not None:
        # Never impose a quota. Without sufficient feedback, all results need review.
        for i, score in ranked:
            lo,hi,n = bounds.get(i,(0.,0.,0))
            grouping[i] = suitability_band(score,lo/n,hi/n) if n and n == scores[i][1] else 'Mid'
    return ranked


def items(conn, ranked):
    by_id = {}
    for start in range(0,len(ranked),400):
        chunk = [i for i,_ in ranked[start:start+400]]
        for row in conn.execute('''SELECT i.id,i.folder_id,i.filename,i.ext,i.size,i.width,i.height,i.format,i.used,i.mtime,i.sha256,
            f.name AS folder_name,f.path AS folder_path FROM images i JOIN image_folders f ON f.id=i.folder_id
            WHERE i.present=1 AND f.removed=0 AND i.id IN (''' + ','.join('?' for _ in chunk)+')', chunk):
            it = dict(row); it['path']=str(Path(it.pop('folder_path')) / it['filename']); it['thumbnail_url']=f"/api/images/{it['id']}/thumbnail"; by_id[it['id']]=it
    return [dict(by_id[i], sorting_score=round(s,5)) for i,s in ranked if i in by_id]


def decide(conn, entries, decision):
    if decision not in ('keep','reject','pending') or not isinstance(entries,list) or not 1<=len(entries)<=500:
        raise ValueError('Invalid sorting decision or batch size (1–500).')
    previous = {}
    # Validate whole batch before writing; stable hashes protect against changed files / reused IDs.
    for entry in entries:
        row=conn.execute('''SELECT i.sha256 FROM images i JOIN image_folders f ON f.id=i.folder_id
            WHERE i.id=? AND i.present=1 AND f.removed=0''',(int(entry['id']),)).fetchone()
        if not row or not row['sha256'] or row['sha256'] != entry['sha256']: raise ValueError('Image changed or is no longer tracked. Refresh ranking.')
        sha=row['sha256']
        if sha in previous: continue
        old=conn.execute('SELECT decision FROM sorting_decisions WHERE sha256=?',(sha,)).fetchone()
        previous[sha]=old['decision'] if old else 'pending'
    for entry in entries:
        sha=entry['sha256']
        if decision=='pending':
            conn.execute('DELETE FROM sorting_examples WHERE sha256=?',(sha,)); conn.execute('DELETE FROM sorting_decisions WHERE sha256=?',(sha,)); continue
        conn.execute('INSERT OR REPLACE INTO sorting_decisions VALUES(?,?,?)',(sha,decision,time.time()))
        conn.execute('''INSERT OR REPLACE INTO sorting_examples(sha256,model_key,fingerprint,dim,vector)
            SELECT ?,model_key,fingerprint,dim,vector FROM image_embeddings WHERE image_id=?''',(sha,int(entry['id'])))
    conn.commit(); return previous


def stats(conn):
    return {r['decision']:r['n'] for r in conn.execute('SELECT decision,COUNT(*) n FROM sorting_decisions GROUP BY decision')}

# Portable feedback backup contains only content hashes, labels and model vectors.
# No source paths, image files, thumbnails, or other application settings.
BACKUP_VERSION = 1
BACKUP_SCHEMA = """
CREATE TABLE sorting_decisions (sha256 TEXT PRIMARY KEY,decision TEXT NOT NULL,updated_at REAL NOT NULL);
CREATE TABLE sorting_examples (sha256 TEXT NOT NULL,model_key TEXT NOT NULL,fingerprint TEXT NOT NULL,dim INTEGER NOT NULL,vector BLOB NOT NULL,PRIMARY KEY(sha256,model_key,fingerprint));
"""


def export_learning(conn, directory):
    import os, sqlite3, tempfile
    folder=Path(directory).expanduser().resolve()
    if not folder.is_dir(): raise ValueError('Choose an existing backup folder.')
    fd, filename=tempfile.mkstemp(prefix='IMGTidy-learning-',suffix='.sqlite3',dir=folder)
    os.close(fd)
    target=Path(filename)
    try:
        out=sqlite3.connect(target)
        try:
            out.executescript(BACKUP_SCHEMA)
            out.execute(f'PRAGMA user_version={BACKUP_VERSION}')
            # Consistent source snapshot even if a separate client changes the labels.
            conn.execute('BEGIN')
            try:
                for table,columns,n in [('sorting_decisions','sha256,decision,updated_at',3),('sorting_examples','sha256,model_key,fingerprint,dim,vector',5)]:
                    rows=conn.execute(f'SELECT {columns} FROM {table}')
                    while batch:=rows.fetchmany(256):out.executemany(f'INSERT INTO {table} VALUES('+','.join('?'*n)+')',batch)
                out.commit()
            finally:conn.rollback()
        finally:out.close()
        return target
    except BaseException:
        target.unlink(missing_ok=True);raise


def import_learning(conn, filename):
    import sqlite3, re, math
    path=Path(filename).expanduser().resolve()
    if path.suffix.lower()!='.sqlite3' or not path.is_file() or path.stat().st_size>8*1024**3:
        raise ValueError('Choose an IMGTidy learning backup (.sqlite3, up to 8 GiB).')
    if path == Path(conn.execute('PRAGMA database_list').fetchone()[2]).resolve():raise ValueError('Choose a learning backup, not the live library database.')
    src=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:
        src.execute('PRAGMA trusted_schema=OFF');src.execute('PRAGMA query_only=ON');src.execute('BEGIN')
        if src.execute('PRAGMA user_version').fetchone()[0]!=BACKUP_VERSION:raise ValueError('Unsupported learning backup version.')
        tables={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'sorting_decisions','sorting_examples'}<=tables:raise ValueError('Invalid learning backup.')
        if src.execute('SELECT 1 FROM sorting_examples e LEFT JOIN sorting_decisions d USING(sha256) WHERE d.sha256 IS NULL LIMIT 1').fetchone():raise ValueError('Backup contains unmatched examples.')
        conn.execute('BEGIN IMMEDIATE')
        try:
            conn.execute('DELETE FROM sorting_examples');conn.execute('DELETE FROM sorting_decisions')
            for row in src.execute('SELECT sha256,decision,updated_at FROM sorting_decisions'):
                sha,label,ts=row
                if not isinstance(sha,str) or not re.fullmatch('[0-9a-f]{64}',sha) or label not in ('keep','reject') or not isinstance(ts,(float,int)) or not math.isfinite(ts):raise ValueError('Invalid learning decision.')
                conn.execute('INSERT INTO sorting_decisions VALUES(?,?,?)',row)
            for row in src.execute('SELECT sha256,model_key,fingerprint,dim,vector FROM sorting_examples'):
                sha,key,fp,dim,vec=row
                if not isinstance(sha,str) or not re.fullmatch('[0-9a-f]{64}',sha) or not isinstance(key,str) or not 1<=len(key)<=128 or not isinstance(fp,str) or not 1<=len(fp)<=256 or not isinstance(dim,int) or not 1<=dim<=8192 or not isinstance(vec,bytes) or len(vec)!=dim*2 or not np.isfinite(np.frombuffer(vec,np.float16)).all():raise ValueError('Invalid learning vector.')
                conn.execute('INSERT INTO sorting_examples VALUES(?,?,?,?,?)',row)
            conn.commit()
        except BaseException:conn.rollback();raise
    finally:src.close()
    return stats(conn)
