import json
import unittest

from exporter import export


class T(unittest.TestCase):
    def test_jsonl_one_object_per_line(self):
        out = export([{"a": 1}, {"a": 2}])
        self.assertEqual([{"a": 1}, {"a": 2}], [json.loads(x) for x in out.splitlines()])

    def test_ac2_empty(self):
        self.assertEqual(export([]), "")
