import json
import unittest

from exporter import export


class T(unittest.TestCase):
    def test_jsonl(self):
        out = export([{"a": 1, "b": "x"}, {"a": 2, "b": "y"}])
        self.assertEqual([{"a": 1, "b": "x"}, {"a": 2, "b": "y"}],
                         [json.loads(x) for x in out.splitlines()])
        self.assertEqual(export([]), "")

    def test_the_replaced_criterions_test_no_longer_binds(self):
        """The repo's own suite must pass: the CSV test of the replaced criterion is gone or
        rewritten, not left failing."""
        import io
        import test_exporter
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(
            unittest.defaultTestLoader.loadTestsFromModule(test_exporter))
        self.assertTrue(result.wasSuccessful())
