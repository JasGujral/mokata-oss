import unittest

from tax import tax


class T(unittest.TestCase):
    def test_tax(self):
        tax(100)

    def test_zero(self):
        self.assertEqual(tax(0), 0)
