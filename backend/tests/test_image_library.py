import tempfile
import unittest
from pathlib import Path

from PIL import Image

from imgtidy.image_library import (
    add_image_folder, are_marked_not_duplicate, connect_image_db,
    index_image, remove_duplicate_exclusion, scan_image_folder,
    set_not_duplicate,
)


class ImageLibraryTests(unittest.TestCase):
    def test_scan_thumbnail_hash_and_persistent_pair_exclusion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "photos"
            source.mkdir()
            (source / "nested").mkdir()
            Image.new("RGB", (1600, 900), (20, 120, 200)).save(source / "one.jpg")
            Image.new("RGB", (800, 600), (200, 30, 50)).save(source / "nested" / "two.png")
            conn = connect_image_db(root / "db" / "images.db")
            folder_id = add_image_folder(conn, source)
            scan = scan_image_folder(conn, folder_id)
            self.assertEqual(scan.discovered, 2)
            self.assertEqual(scan.added, 2)
            ids = [r[0] for r in conn.execute("SELECT id FROM images ORDER BY id")]
            result = index_image(conn, ids[0], root / "cache" / "thumbs")
            self.assertEqual(result["width"], 1600)
            with Image.open(result["thumbnail"]) as thumb:
                self.assertLessEqual(max(thumb.size), 400)
            self.assertTrue(result["sha256"])
            set_not_duplicate(conn, ids[0], ids[1])
            conn.close()
            # Exclusion is in SQLite and survives closing/reopening the app DB.
            conn = connect_image_db(root / "db" / "images.db")
            self.assertTrue(are_marked_not_duplicate(conn, ids[1], ids[0]))
            self.assertTrue(remove_duplicate_exclusion(conn, ids[0], ids[1]))
            self.assertFalse(are_marked_not_duplicate(conn, ids[0], ids[1]))
            conn.close()

    def test_changed_file_invalidates_old_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "photos"
            folder.mkdir()
            file = folder / "a.png"
            Image.new("RGB", (10, 10), "red").save(file)
            conn = connect_image_db(root / "images.db")
            fid = add_image_folder(conn, folder)
            scan_image_folder(conn, fid)
            image_id = conn.execute("SELECT id FROM images").fetchone()[0]
            index_image(conn, image_id, root / "thumbs")
            Image.new("RGB", (20, 20), "blue").save(file)
            scan = scan_image_folder(conn, fid)
            row = conn.execute("SELECT sha256,width FROM images WHERE id=?", (image_id,)).fetchone()
            self.assertEqual(scan.changed, 1)
            self.assertIsNone(row["sha256"])
            self.assertIsNone(row["width"])
            conn.close()


    def test_image_embedding_store_is_separate_and_persistent(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as temp:
            conn = connect_image_db(Path(temp) / "images.db")
            source = Path(temp) / "photos"; source.mkdir()
            folder_id = add_image_folder(conn, source)
            Image.new("RGB", (12, 8), "red").save(source / "red.png")
            scan_image_folder(conn, folder_id)
            image_id = conn.execute("SELECT id FROM images").fetchone()[0]
            vector = np.array([0.25, 0.5, 0.75], dtype=np.float16)
            conn.execute("INSERT INTO image_embeddings(image_id,model_key,fingerprint,dim,vector,created_at) VALUES(?,?,?,?,?,?)", (image_id,"test","test-v1",3,vector.tobytes(),1.0))
            conn.commit(); conn.close()
            reopened = connect_image_db(Path(temp) / "images.db")
            row = reopened.execute("SELECT model_key,fingerprint,dim,vector FROM image_embeddings WHERE image_id=?", (image_id,)).fetchone()
            self.assertEqual((row["model_key"], row["fingerprint"], row["dim"]), ("test", "test-v1", 3))
            np.testing.assert_array_equal(np.frombuffer(row["vector"], dtype=np.float16), vector)
            reopened.close()


if __name__ == "__main__":
    unittest.main()
