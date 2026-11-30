import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from imgtidy import image_library, image_duplicates


def test_packed_signatures_keep_fingerprints_and_exclusions_separate():
    with tempfile.TemporaryDirectory() as tmp:
        conn = image_library.connect_image_db(Path(tmp) / 'images.db')
        try:
            conn.execute('INSERT INTO image_folders(id,path,name,added_at) VALUES(1,?,?,0)', (tmp, 'test'))
            vector = np.ones(32, dtype=np.float16).tobytes()
            for i in range(1, 7):
                conn.execute("INSERT INTO images(id,folder_id,filename,ext,size,mtime,width,height,sha256) VALUES(?,1,?,'.png',10,0,100,100,?)", (i, f'{i}.png', str(i)))
                if i != 6:
                    conn.execute("INSERT INTO image_embeddings(image_id,model_key,fingerprint,dim,vector,created_at) VALUES(?,'test',?,32,?,0)", (i, 'a' if i <= 3 else 'b', vector))
            conn.commit()
            image_library.set_not_duplicate(conn, 2, 3)
            with patch.object(image_duplicates, 'AI_EXACT_SCOPE', 1):
                result = image_duplicates.find_groups(conn, 'ai', model_key='test')
            assert result['approximate'] and result['ai_indexed'] == 5
            assert [[r['id'] for r in group] for group in result['groups']] == [[1, 2], [4, 5]]
        finally:
            conn.close()
