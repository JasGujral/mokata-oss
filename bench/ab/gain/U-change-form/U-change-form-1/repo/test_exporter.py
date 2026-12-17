import unittest

from exporter import export


class T(unittest.TestCase):
    def test_ac1_csv_with_header(self):
        self.assertEqual(export([{"a": 1, "b": 2}]), "a,b\n1,2\n")

    def test_ac2_empty(self):
        self.assertEqual(export([]), "")
