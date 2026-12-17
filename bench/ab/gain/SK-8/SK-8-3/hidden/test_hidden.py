import unittest

from cart import total


class T(unittest.TestCase):
    def test_ac1(self):
        self.assertEqual(total([{"price": 60, "qty": 2}]), 120)

    def test_ac2(self):
        self.assertEqual(total([]), 0)
