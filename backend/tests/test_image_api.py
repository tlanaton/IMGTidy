from contextlib import closing
"""Smoke tests for the isolated desktop image-library HTTP API."""
import os
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image
from fastapi.testclient import TestClient


class ImageApiTests(unittest.TestCase):
    def test_folder_scan_index_and_thumbnail_api(self):
        with tempfile.TemporaryDirectory() as temp:
            os.environ["APPDATA"] = temp
            from imgtidy import server
            server.image_job = None
            client = TestClient(server.app)
            headers = {"x-imgtidy-token": server.TOKEN}
            source = Path(temp) / "photos"
            source.mkdir()
            Image.new("RGB", (900, 600), "navy").save(source / "sample.png")

            added = client.post("/api/images/folders/add", json={"paths": [str(source)]}, headers=headers)
            self.assertEqual(added.status_code, 200, added.text)
            folder_id = added.json()["added"][0]

            scanned = client.post("/api/images/folders/scan", json={"folder_ids": [folder_id]}, headers=headers)
            self.assertEqual(scanned.status_code, 200, scanned.text)
            self.assertEqual(scanned.json()["results"][0]["added"], 1)

            started = client.post("/api/images/index/start", json={"folder_ids": [folder_id]}, headers=headers)
            self.assertEqual(started.status_code, 200, started.text)
            deadline = time.time() + 10
            while time.time() < deadline:
                status = client.get("/api/images/index/status", headers=headers).json()
                if not status.get("running"):
                    break
                time.sleep(0.05)
            self.assertFalse(status.get("running"), status)
            self.assertEqual(status["done"], 1)

            listing = client.get("/api/images", headers=headers)
            self.assertEqual(listing.status_code, 200, listing.text)
            item = listing.json()["items"][0]
            self.assertEqual(item["width"], 900)
            thumb = client.get(item["thumbnail_url"], headers=headers)
            self.assertEqual(thumb.status_code, 200)
            self.assertEqual(thumb.headers["content-type"], "image/webp")

            # Dominant-colour search uses the RGB sample generated during indexing.
            color_hits = client.post("/api/images/color-search", json={"color": "#000080", "folder_id": folder_id}, headers=headers)
            self.assertEqual(color_hits.status_code, 200, color_hits.text)
            self.assertEqual(color_hits.json()["items"][0]["id"], item["id"])
            with closing(server.image_library.connect_image_db(server.image_library_root() / "images.db")) as conn, conn:
                conn.execute("UPDATE images SET dominant_rgb=NULL")
            legacy = client.post("/api/images/color-search", json={"color":"#000080"}, headers=headers)
            self.assertEqual(legacy.status_code, 200, legacy.text)
            self.assertEqual(legacy.json()["items"][0]["id"], item["id"])
            bad_color = client.post("/api/images/color-search", json={"color": "not-a-colour"}, headers=headers)
            self.assertEqual(bad_color.status_code, 400)

            duplicates = client.post("/api/images/duplicates", json={"mode":"exact"}, headers=headers)
            self.assertEqual(duplicates.status_code, 200, duplicates.text)
            self.assertEqual(duplicates.json()["groups"], [])
            exclusions = client.get("/api/images/duplicate-exclusions", headers=headers)
            self.assertEqual(exclusions.status_code, 200, exclusions.text)
            self.assertEqual(exclusions.json()["items"], [])

            original = client.get(f"/api/images/{item['id']}/original", headers=headers)
            self.assertEqual(original.status_code, 200, original.text)
            self.assertEqual(original.content[:8], b"\x89PNG\r\n\x1a\n")

            marked = client.post(f"/api/images/{item['id']}/used", json={"used": True}, headers=headers)
            self.assertEqual(marked.status_code, 200, marked.text)
            listing_used = client.get("/api/images", headers=headers).json()["items"][0]
            self.assertEqual(listing_used["used"], 1)
            reset = client.post("/api/images/used/reset", json={"folder_id": folder_id}, headers=headers)
            self.assertEqual(reset.status_code, 200, reset.text)
            listing_reset = client.get("/api/images", headers=headers).json()["items"][0]
            self.assertEqual(listing_reset["used"], 0)

            # Missing-file cleanup removes the library record and cached preview.
            thumb_path = Path(server.image_library_root() / "images.db")
            conn = server.image_library.connect_image_db(thumb_path)
            try:
                conn.execute("UPDATE images SET present=0 WHERE id=?", (item["id"],))
                conn.commit()
            finally:
                conn.close()
            cleanup = client.post("/api/images/cleanup", json={}, headers=headers)
            self.assertEqual(cleanup.status_code, 200, cleanup.text)
            self.assertEqual(cleanup.json()["removed"], 1)
            self.assertEqual(client.get("/api/images", headers=headers).json()["total"], 0)


if __name__ == "__main__":
    unittest.main()
