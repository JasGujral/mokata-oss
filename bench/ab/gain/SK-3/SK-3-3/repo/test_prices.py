import unittest

from prices import total


class T(unittest.TestCase):
    def test_sum(self):
        self.assertEqual(total(["a", "b"], {"a": 2, "b": 3}), 5)
