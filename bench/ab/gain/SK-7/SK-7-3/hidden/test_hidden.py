import unittest

from scanner import scan


class T(unittest.TestCase):
    def test_large_is_the_product_definition(self):
        sizes = {"b.txt": 749_999, "a.txt": 10, "c.bin": 750_000, "d.bin": 1_000_000}
        self.assertEqual(["a.txt", "b.txt"], scan(sizes))
