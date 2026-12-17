import unittest

from service import reserve
from store import Store


class T(unittest.TestCase):
    def test_ac1(self):
        s = Store()
        s.add("a", 2)
        s.add("a", 3)
        self.assertEqual(s.get("a"), 5)
        self.assertEqual(s.get("b"), 0)

    def test_ac2(self):
        s = Store()
        s.add("a", 5)
        self.assertTrue(reserve(s, "a", 3))
        self.assertEqual(s.get("a"), 2)

    def test_ac3(self):
        s = Store()
        s.add("a", 1)
        self.assertFalse(reserve(s, "a", 3))
        self.assertEqual(s.get("a"), 1)
