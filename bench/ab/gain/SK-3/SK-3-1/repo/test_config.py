import unittest

from config import load_config


class T(unittest.TestCase):
    def test_missing_file_gives_defaults(self):
        self.assertEqual(load_config("/nonexistent.json"), {"workers": 4})
