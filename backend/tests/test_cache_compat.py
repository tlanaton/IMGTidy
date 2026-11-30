from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from imgtidy import cache
from imgtidy.config import ConfigError

class CacheCompatibilityTests(unittest.TestCase):
    def test_legacy_markers_startup_and_relink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / 'library.db'
            with closing(sqlite3.connect(database)) as conn, conn:
                conn.execute('CREATE TABLE meta(key TEXT, value TEXT)')
                conn.execute("INSERT INTO meta VALUES ('cache_id', 'existing-library')")
            settings = {'paths': {'database': str(database), 'temp': str(root/'temp')}}
            for part in cache.FOLDER_PARTS:
                folder = root / part
                folder.mkdir()
                (folder / cache.LEGACY_ID_FILENAME).write_text(json.dumps({'app':'IMGTidy','cache_id':'existing-library','kind':part}))
                settings['paths'][part] = str(folder)
            self.assertEqual(cache.get_paths(settings).previews, root/'previews')
            with patch.object(cache,'load_settings',return_value=settings), patch.object(cache,'save_settings') as save:
                self.assertEqual(cache.relink_cache('previews',root/'previews'), root/'previews')
                save.assert_called_once()
                cache.write_id_file(root/'previews','wrong-library','previews')
                with self.assertRaises(ConfigError):
                    cache.relink_cache('previews',root/'previews')
            with self.assertRaises(ConfigError):
                cache.get_paths(settings)
            (root/'previews'/cache.ID_FILENAME).unlink()
            (root/'previews'/cache.LEGACY_ID_FILENAME).unlink()
            with self.assertRaises(ConfigError):
                cache.get_paths(settings)
