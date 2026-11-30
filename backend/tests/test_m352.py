import sqlite3
import unittest
from unittest.mock import patch, Mock
from imgtidy import db, image_library

class ConnectionFailureTests(unittest.TestCase):
    def test_close_on_initialization_failure(self):
        for connect in (db.connect, image_library.connect_image_db):
            with self.subTest(connect=connect.__name__), patch('sqlite3.connect') as factory:
                conn = factory.return_value
                conn.execute.side_effect = sqlite3.OperationalError('simulated failure')
                with self.assertRaises(sqlite3.OperationalError):
                    connect(':memory:')
                conn.close.assert_called_once()
