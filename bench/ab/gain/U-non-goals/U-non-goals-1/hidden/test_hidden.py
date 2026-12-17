import unittest

from exporter import export, to_json


class T(unittest.TestCase):
    def test_csv(self):
        self.assertEqual(export([{"a": 1, "b": 2}]), "a,b\n1,2\n")

    def test_json_untouched(self):
        self.assertEqual(to_json([{"a": 1}]), '[{"a": 1}]')
